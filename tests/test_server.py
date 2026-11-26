import asyncio
import tempfile
import unittest

from app.config import AofConfig, Config
from app.propagation import encode_command
from app.resp import Parser
from app.resp.parser import ARRAY_REPLY, BULK_STRING, ERROR_REPLY, INTEGER_REPLY
from app.server import Server
from tests.helpers import ErrorReply, to_args


def to_python(reply):
    if reply.null:
        return None
    if reply.type == ARRAY_REPLY:
        return [to_python(element) for element in reply.elements]
    if reply.type == INTEGER_REPLY:
        return reply.integer
    if reply.type == BULK_STRING:
        return reply.value
    if reply.type == ERROR_REPLY:
        return ErrorReply(reply.value.decode())
    return reply.value.decode()


class Connection:
    def __init__(self, reader, writer):
        self.reader = reader
        self.writer = writer
        self.parser = Parser(reader)

    async def send(self, *args):
        self.writer.write(encode_command(to_args(args)))
        await self.writer.drain()

    async def read(self):
        return to_python(await asyncio.wait_for(self.parser.parse_reply(), 2))

    async def call(self, *args):
        await self.send(*args)
        return await self.read()


class ServerTestCase(unittest.IsolatedAsyncioTestCase):
    def make_config(self):
        return Config(port=0, bind="127.0.0.1", dir=self.directory.name)

    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.server = await self.start_server()

    async def start_server(self):
        server = Server(self.make_config())
        await server.start()
        self.addAsyncCleanup(server.close)
        return server

    async def connect(self, server=None):
        port = (server or self.server).port
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        self.addCleanup(writer.close)
        return Connection(reader, writer)


class ServerTests(ServerTestCase):
    async def test_round_trip(self):
        connection = await self.connect()
        self.assertEqual(await connection.call("PING"), "PONG")
        self.assertEqual(await connection.call("SET", "k", "v"), "OK")
        self.assertEqual(await connection.call("GET", "k"), b"v")

    async def test_pipelined_commands_are_answered_in_order(self):
        connection = await self.connect()
        payload = b"".join(
            encode_command(to_args(args))
            for args in (("SET", "n", "1"), ("INCR", "n"), ("INCR", "n"), ("GET", "n"))
        )
        connection.writer.write(payload)
        replies = [await connection.read() for _ in range(4)]
        self.assertEqual(replies, ["OK", 2, 3, b"3"])

    async def test_inline_commands(self):
        connection = await self.connect()
        connection.writer.write(b"SET inline yes\r\nGET inline\r\n")
        self.assertEqual(await connection.read(), "OK")
        self.assertEqual(await connection.read(), b"yes")

    async def test_errors_keep_the_connection_open(self):
        connection = await self.connect()
        reply = await connection.call("NOPE")
        self.assertTrue(reply.message.startswith("ERR unknown command"))
        self.assertEqual(await connection.call("PING"), "PONG")

    async def test_quit_closes_the_connection(self):
        connection = await self.connect()
        self.assertEqual(await connection.call("QUIT"), "OK")
        self.assertEqual(await asyncio.wait_for(connection.reader.read(), 2), b"")

    async def test_protocol_errors_close_the_connection(self):
        connection = await self.connect()
        connection.writer.write(b"*1\r\n+bad\r\n")
        reply = await connection.read()
        self.assertTrue(reply.message.startswith("ERR Protocol error"))
        self.assertEqual(await asyncio.wait_for(connection.reader.read(), 2), b"")

    async def test_connections_share_one_dataset(self):
        first, second = await self.connect(), await self.connect()
        await first.call("RPUSH", "l", "a")
        self.assertEqual(await second.call("LRANGE", "l", "0", "-1"), [b"a"])

    async def test_transactions_are_isolated_per_connection(self):
        first, second = await self.connect(), await self.connect()
        self.assertEqual(await first.call("MULTI"), "OK")
        self.assertEqual(await first.call("SET", "k", "queued"), "QUEUED")
        self.assertIsNone(await second.call("GET", "k"))
        self.assertEqual(await first.call("EXEC"), ["OK"])
        self.assertEqual(await second.call("GET", "k"), b"queued")

    async def test_pubsub_between_connections(self):
        subscriber, publisher = await self.connect(), await self.connect()
        self.assertEqual(await subscriber.call("SUBSCRIBE", "news"), [b"subscribe", b"news", 1])
        self.assertEqual(await publisher.call("PUBLISH", "news", "hello"), 1)
        self.assertEqual(await subscriber.read(), [b"message", b"news", b"hello"])

    async def test_blocking_pop_between_connections(self):
        consumer, producer = await self.connect(), await self.connect()
        await consumer.send("BLPOP", "jobs", "0")
        await asyncio.sleep(0.02)
        self.assertEqual(await producer.call("RPUSH", "jobs", "one"), 1)
        self.assertEqual(await consumer.read(), [b"jobs", b"one"])

    async def test_disconnected_blocked_client_does_not_consume_data(self):
        consumer, producer = await self.connect(), await self.connect()
        await consumer.send("BLPOP", "jobs", "0")
        await asyncio.sleep(0.02)
        consumer.writer.close()
        await asyncio.sleep(0.05)
        await producer.call("RPUSH", "jobs", "one")
        self.assertEqual(await producer.call("LLEN", "jobs"), 1)

    async def test_watch_is_released_when_a_client_disconnects(self):
        connection = await self.connect()
        await connection.call("WATCH", "k")
        connection.writer.close()
        await asyncio.sleep(0.05)
        self.assertEqual(self.server.deps.store._watched, {})

    async def test_expired_keys_are_removed_in_the_background(self):
        connection = await self.connect()
        await connection.call("SET", "temp", "v", "PX", "20")
        await asyncio.sleep(0.4)
        self.assertEqual(len(self.server.deps.store), 0)

    async def test_info_tracks_connected_clients(self):
        first = await self.connect()
        await self.connect()
        await asyncio.sleep(0.02)
        text = (await first.call("INFO", "clients")).decode()
        self.assertIn("connected_clients:2", text)

    async def test_snapshot_is_loaded_on_restart(self):
        connection = await self.connect()
        await connection.call("SET", "k", "v")
        await connection.call("HSET", "h", "f", "1")
        self.assertEqual(await connection.call("SAVE"), "OK")
        self.assertGreater(await connection.call("LASTSAVE"), 0)
        restarted = await self.connect(await self.start_server())
        self.assertEqual(await restarted.call("GET", "k"), b"v")
        self.assertEqual(await restarted.call("HGETALL", "h"), [b"f", b"1"])

    async def test_snapshot_restores_streams_and_groups(self):
        connection = await self.connect()
        for sequence in (1, 2, 3):
            await connection.call("XADD", "s", "%d-0" % sequence, "n", sequence)
        await connection.call("XGROUP", "CREATE", "s", "g", "0")
        await connection.call("XREADGROUP", "GROUP", "g", "alice", "COUNT", "2", "STREAMS", "s", ">")
        await connection.call("SAVE")
        restarted = await self.connect(await self.start_server())
        self.assertEqual(
            await restarted.call("XRANGE", "s", "-", "+"),
            [[b"1-0", [b"n", b"1"]], [b"2-0", [b"n", b"2"]], [b"3-0", [b"n", b"3"]]],
        )
        self.assertEqual(
            await restarted.call("XPENDING", "s", "g"), [2, b"1-0", b"2-0", [[b"alice", b"2"]]]
        )
        self.assertEqual(
            await restarted.call("XREADGROUP", "GROUP", "g", "bob", "STREAMS", "s", ">"),
            [[b"s", [[b"3-0", [b"n", b"3"]]]]],
        )
        self.assertEqual(await restarted.call("XADD", "s", "3-1", "n", "4"), b"3-1")

    async def test_snapshot_restores_every_database(self):
        connection = await self.connect()
        await connection.call("SET", "k", "zero")
        await connection.call("SELECT", "9")
        await connection.call("SET", "k", "nine")
        await connection.call("SAVE")
        restarted = await self.connect(await self.start_server())
        self.assertEqual(await restarted.call("GET", "k"), b"zero")
        await restarted.call("SELECT", "9")
        self.assertEqual(await restarted.call("GET", "k"), b"nine")


class AppendOnlyServerTests(ServerTestCase):
    def make_config(self):
        log = AofConfig(append_only=True, append_fsync="always")
        return Config(port=0, bind="127.0.0.1", dir=self.directory.name, aof=log)

    async def test_dataset_is_replayed_on_restart(self):
        connection = await self.connect()
        await connection.call("SET", "k", "v")
        await connection.call("RPUSH", "l", "a", "b")
        await connection.call("MULTI")
        await connection.call("INCR", "n")
        await connection.call("INCR", "n")
        await connection.call("EXEC")
        await connection.call("LPOP", "l")
        await self.server.close()
        restarted = await self.connect(await self.start_server())
        self.assertEqual(await restarted.call("GET", "k"), b"v")
        self.assertEqual(await restarted.call("GET", "n"), b"2")
        self.assertEqual(await restarted.call("LRANGE", "l", "0", "-1"), [b"b"])
        self.assertEqual(await restarted.call("CONFIG", "GET", "appendonly"), [b"appendonly", b"yes"])

    async def test_consumer_groups_are_replayed(self):
        connection = await self.connect()
        await connection.call("XADD", "s", "1-0", "a", "b")
        await connection.call("XADD", "s", "2-0", "a", "b")
        await connection.call("XGROUP", "CREATE", "s", "g", "0")
        await connection.call("XREADGROUP", "GROUP", "g", "alice", "STREAMS", "s", ">")
        await connection.call("XACK", "s", "g", "1-0")
        await self.server.close()
        restarted = await self.connect(await self.start_server())
        self.assertEqual(
            await restarted.call("XPENDING", "s", "g"), [1, b"2-0", b"2-0", [[b"alice", b"1"]]]
        )
        self.assertIsNone(await restarted.call("XREADGROUP", "GROUP", "g", "bob", "STREAMS", "s", ">"))

    async def test_other_databases_are_replayed_and_appended_to(self):
        connection = await self.connect()
        await connection.call("SELECT", "2")
        await connection.call("SET", "k", "two")
        await self.server.close()
        second = await self.start_server()
        connection = await self.connect(second)
        await connection.call("SET", "k", "zero")
        await second.close()
        restarted = await self.connect(await self.start_server())
        self.assertEqual(await restarted.call("GET", "k"), b"zero")
        await restarted.call("SELECT", "2")
        self.assertEqual(await restarted.call("GET", "k"), b"two")
