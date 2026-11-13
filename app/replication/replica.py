import asyncio
import logging

from app.client import Client
from app.command import execute_replica
from app.errors import RedisError
from app.persistence import rdb
from app.propagation import encode_command
from app.resp.parser import ERROR_REPLY, SIMPLE_STRING, ConnectionClosed, Parser, ProtocolError

log = logging.getLogger("redis")

RETRY_DELAY = 1.0
READ_LIMIT = 1 << 26


class ReplicationError(Exception):
    pass


def _is_getack(args):
    return len(args) >= 2 and args[0].upper() == b"REPLCONF" and args[1].upper() == b"GETACK"


class Replica:
    def __init__(self, config, deps):
        self.config = config
        self.deps = deps
        self.offset = 0
        self.connected = False
        self._writer = None
        self._parser = None

    async def run(self):
        while True:
            try:
                await self.sync()
            except (OSError, ConnectionClosed, ProtocolError, ReplicationError, rdb.RdbError) as exc:
                log.warning("replication link failed: %s", exc)
            finally:
                self._close()
            await asyncio.sleep(RETRY_DELAY)

    async def sync(self):
        master = self.config.replica_of
        reader, self._writer = await asyncio.open_connection(
            master.host, master.port, limit=READ_LIMIT
        )
        self._parser = Parser(reader)
        await self._handshake()
        self.connected = True
        log.info("synchronised with master %s:%d", master.host, master.port)
        await self._stream()

    def _close(self):
        self.connected = False
        if self._writer is not None:
            self._writer.close()
            self._writer = None

    async def _send(self, *args):
        self._writer.write(encode_command(list(args)))
        await self._writer.drain()
        return await self._parser.parse_reply()

    async def _expect_ok(self, label, *args):
        reply = await self._send(*args)
        if reply.type == ERROR_REPLY:
            raise ReplicationError("%s: %s" % (label, reply.value.decode("utf-8", "replace")))

    async def _handshake(self):
        reply = await self._send(b"PING")
        if reply.type != SIMPLE_STRING or reply.value != b"PONG":
            raise ReplicationError("unexpected PING response: %r" % reply.value)
        port = b"%d" % self.config.port
        await self._expect_ok("REPLCONF listening-port", b"REPLCONF", b"listening-port", port)
        await self._expect_ok("REPLCONF capa", b"REPLCONF", b"capa", b"psync2")
        reply = await self._send(b"PSYNC", b"?", b"-1")
        if reply.type != SIMPLE_STRING:
            raise ReplicationError("unexpected PSYNC response: %r" % reply.value)
        parts = reply.value.split()
        self._load(await self._parser.read_rdb())
        if len(parts) == 3 and parts[0] == b"FULLRESYNC" and parts[2].isdigit():
            self.offset = int(parts[2])
        else:
            self.offset = 0

    def _load(self, snapshot):
        store = self.deps.store
        store.clear()
        for entry in rdb.decode(snapshot):
            store.set(entry.key, entry.value, entry.expires_at)

    async def _stream(self):
        client = Client()
        while True:
            before = self._parser.consumed
            args = await self._parser.parse()
            consumed = self._parser.consumed - before
            if args and _is_getack(args):
                self._writer.write(encode_command([b"REPLCONF", b"ACK", b"%d" % self.offset]))
                await self._writer.drain()
            elif args:
                try:
                    await execute_replica(client, args, self.deps)
                except RedisError as exc:
                    log.warning("replicated command %r failed: %s", args[0], exc.message)
            self.offset += consumed
