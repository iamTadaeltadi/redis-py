import asyncio
import tempfile
import unittest

from app.client import Client
from app.command import execute
from app.config import Config, MasterAddress
from app.persistence import rdb
from app.propagation import encode_command
from app.replication.master import GETACK
from app.server import Server
from tests.helpers import CommandTestCase, FakeWriter, to_args


class MasterTests(CommandTestCase):
    async def attach_replica(self):
        replica = self.new_client()
        self.assertEqual(await self.cmd("REPLCONF", "listening-port", "6380", client=replica), "OK")
        self.assertEqual(await self.cmd("REPLCONF", "capa", "psync2", client=replica), "OK")
        await self.raw("PSYNC", "?", "-1", client=replica)
        return replica

    async def test_psync_sends_fullresync_and_snapshot(self):
        await self.cmd("SET", "k", "v")
        offset = self.deps.repl.offset
        reply = await self.raw("PSYNC", "?", "-1", client=self.new_client())
        header, rest = reply.split(b"\r\n", 1)
        self.assertEqual(header, b"+FULLRESYNC %s %d" % (self.deps.config.replica_id.encode(), offset))
        length, snapshot = rest.split(b"\r\n", 1)
        self.assertEqual(length, b"$%d" % len(snapshot))
        self.assertEqual([(entry.key, entry.value) for entry in rdb.decode(snapshot)], [(b"k", b"v")])

    async def test_writes_are_propagated_to_replicas(self):
        replica = await self.attach_replica()
        await self.cmd("SET", "a", "1")
        await self.cmd("GET", "a")
        await self.cmd("DEL", "a")
        expected = encode_command([b"SET", b"a", b"1"]) + encode_command([b"DEL", b"a"])
        self.assertEqual(replica.writer.take(), expected)
        self.assertEqual(self.deps.repl.offset, len(expected))
        self.assertEqual(self.client.write_offset, len(expected))

    async def test_select_is_sent_before_writes_to_other_databases(self):
        replica = await self.attach_replica()
        await self.cmd("SELECT", "3")
        await self.cmd("SET", "a", "1")
        await self.cmd("SET", "b", "2")
        expected = encode_command([b"SELECT", b"3"])
        expected += encode_command([b"SET", b"a", b"1"]) + encode_command([b"SET", b"b", b"2"])
        self.assertEqual(replica.writer.take(), expected)

    async def test_new_replicas_start_from_database_zero(self):
        first = await self.attach_replica()
        await self.cmd("SELECT", "3")
        await self.cmd("SET", "a", "1")
        first.writer.take()
        second = await self.attach_replica()
        self.assertEqual(first.writer.take(), encode_command([b"SELECT", b"0"]))
        await self.cmd("SET", "b", "2")
        expected = encode_command([b"SELECT", b"3"]) + encode_command([b"SET", b"b", b"2"])
        self.assertEqual(first.writer.take(), expected)
        self.assertTrue(second.writer.take().endswith(expected))

    async def test_info_reports_replicas_and_offset(self):
        await self.attach_replica()
        await self.cmd("SET", "a", "1")
        text = (await self.cmd("INFO", "replication")).decode()
        self.assertIn("connected_slaves:1", text)
        self.assertIn("master_repl_offset:%d" % self.deps.repl.offset, text)

    async def test_wait_without_replicas(self):
        self.assertEqual(await self.cmd("WAIT", "0", "100"), 0)
        self.assertEqual(await self.cmd("WAIT", "3", "10"), 0)

    async def test_wait_counts_replicas_when_nothing_is_pending(self):
        await self.attach_replica()
        await self.attach_replica()
        self.assertEqual(await self.cmd("WAIT", "2", "100"), 2)

    async def test_wait_times_out_when_replicas_stay_silent(self):
        replica = await self.attach_replica()
        await self.cmd("SET", "a", "1")
        replica.writer.take()
        self.assertEqual(await self.cmd("WAIT", "1", "20"), 0)
        self.assertEqual(replica.writer.take(), GETACK)

    async def test_wait_returns_once_replicas_acknowledge(self):
        fast = await self.attach_replica()
        await self.attach_replica()
        await self.cmd("SET", "a", "1")
        target = self.client.write_offset
        waiting = asyncio.create_task(self.cmd("WAIT", "1", "2000"))
        await asyncio.sleep(0.01)
        self.assertFalse(waiting.done())
        self.assertIsNone(await self.raw("REPLCONF", "ACK", target, client=fast))
        self.assertEqual(await asyncio.wait_for(waiting, 1), 1)

    async def test_disconnected_replicas_are_forgotten(self):
        replica = await self.attach_replica()
        self.deps.repl.remove(replica)
        await self.cmd("SET", "a", "1")
        self.assertEqual(replica.writer.take(), b"")

    async def test_wait_validates_arguments(self):
        self.assertError(await self.cmd("WAIT", "x", "1"), "ERR value is not an integer")
        self.assertError(await self.cmd("WAIT", "1", "-1"), "ERR timeout is negative")


class ReplicaRoleTests(CommandTestCase):
    def make_config(self):
        return Config(replica_of=MasterAddress("127.0.0.1", 1))

    async def test_replica_reports_its_role(self):
        text = (await self.cmd("INFO", "replication")).decode()
        self.assertIn("role:slave", text)
        self.assertIn("master_link_status:down", text)

    async def test_replica_rejects_client_writes(self):
        self.assertError(await self.cmd("SET", "k", "v"), "READONLY")
        self.assertIsNone(await self.cmd("GET", "k"))

    async def test_replica_does_not_serve_psync(self):
        self.assertError(await self.cmd("PSYNC", "?", "-1"), "ERR PSYNC/REPLCONF is not supported")


class ReplicationLinkTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.master = Server(Config(port=0, bind="127.0.0.1", dir=self.directory.name))
        await self.master.start()
        self.addAsyncCleanup(self.master.close)
        self.client = Client(None, FakeWriter())
        self.client.user = self.master.deps.acl.initial_user()

    async def on_master(self, *args):
        return await execute(self.client, to_args(args), self.master.deps)

    async def start_replica(self):
        address = MasterAddress("127.0.0.1", self.master.port)
        replica = Server(
            Config(port=0, bind="127.0.0.1", dir=self.directory.name, replica_of=address)
        )
        await replica.start()
        self.addAsyncCleanup(replica.close)
        await self.until(lambda: replica.deps.replica.connected)
        return replica

    async def until(self, condition):
        for _ in range(400):
            if condition():
                return
            await asyncio.sleep(0.005)
        self.fail("condition was not met in time")

    async def test_replica_loads_snapshot_and_follows_writes(self):
        await self.on_master("SET", "before", "1")
        await self.on_master("RPUSH", "list", "a", "b")
        replica = await self.start_replica()
        store = replica.deps.store
        self.assertEqual(store.get(b"before").value, b"1")
        self.assertEqual(list(store.get(b"list").value), [b"a", b"b"])
        await self.on_master("SET", "after", "2")
        await self.on_master("MULTI")
        await self.on_master("INCR", "counter")
        await self.on_master("INCR", "counter")
        await self.on_master("EXEC")
        await self.until(lambda: store.get(b"counter") is not None)
        self.assertEqual(store.get(b"after").value, b"2")
        self.assertEqual(store.get(b"counter").value, b"2")
        await self.until(lambda: replica.deps.replica.offset == self.master.deps.repl.offset)
        observer = Client(None, FakeWriter())
        observer.user = replica.deps.acl.initial_user()
        info = await execute(observer, to_args(("INFO", "replication")), replica.deps)
        self.assertIn(b"master_link_status:up", info)
        self.assertIn(b"master_repl_offset:%d" % self.master.deps.repl.offset, info)

    async def test_replica_loads_every_database_from_the_snapshot(self):
        await self.on_master("SET", "k", "zero")
        await self.on_master("SELECT", "4")
        await self.on_master("SET", "k", "four")
        replica = await self.start_replica()
        self.assertEqual(replica.deps.stores[0].get(b"k").value, b"zero")
        self.assertEqual(replica.deps.stores[4].get(b"k").value, b"four")

    async def test_replica_follows_writes_to_other_databases(self):
        replica = await self.start_replica()
        await self.on_master("SELECT", "6")
        await self.on_master("SET", "k", "six")
        await self.on_master("SWAPDB", "6", "7")
        await self.on_master("SELECT", "0")
        await self.on_master("SET", "done", "1")
        await self.until(lambda: replica.deps.stores[0].get(b"done") is not None)
        self.assertIsNone(replica.deps.stores[6].get(b"k"))
        self.assertEqual(replica.deps.stores[7].get(b"k").value, b"six")

    async def test_replica_loads_streams_from_the_snapshot(self):
        await self.on_master("XADD", "s", "1-0", "a", "b")
        await self.on_master("XADD", "s", "2-0", "a", "c")
        await self.on_master("XGROUP", "CREATE", "s", "g", "0")
        await self.on_master("XREADGROUP", "GROUP", "g", "alice", "COUNT", "1", "STREAMS", "s", ">")
        replica = await self.start_replica()
        stream = replica.deps.store.get(b"s").value
        self.assertEqual(stream.entries, [((1, 0), [b"a", b"b"]), ((2, 0), [b"a", b"c"])])
        self.assertEqual(stream.groups[b"g"].pending_ids(), [(1, 0)])
        await self.on_master("XREADGROUP", "GROUP", "g", "alice", "STREAMS", "s", ">")
        await self.until(lambda: len(stream.groups[b"g"].pending) == 2)
        self.assertEqual(stream.groups[b"g"].last_id, (2, 0))

    async def test_replica_follows_consumer_group_state(self):
        replica = await self.start_replica()
        for sequence in (1, 2, 3):
            await self.on_master("XADD", "s", "%d-0" % sequence, "n", sequence)
        await self.on_master("XGROUP", "CREATE", "s", "g", "0")
        await self.on_master("XREADGROUP", "GROUP", "g", "alice", "COUNT", "2", "STREAMS", "s", ">")
        await self.on_master("XACK", "s", "g", "1-0")
        await self.on_master("XAUTOCLAIM", "s", "g", "bob", "0", "0")
        await self.on_master("SET", "done", "1")
        await self.until(lambda: replica.deps.store.get(b"done") is not None)
        ours = self.master.deps.store.get(b"s").value.groups[b"g"]
        theirs = replica.deps.store.get(b"s").value.groups[b"g"]
        self.assertEqual((theirs.last_id, theirs.entries_read), (ours.last_id, ours.entries_read))
        self.assertEqual(sorted(theirs.consumers), [b"alice", b"bob"])
        self.assertEqual(theirs.pending_ids(), [(2, 0)])
        pending = theirs.pending[(2, 0)]
        self.assertEqual((pending.consumer.name, pending.deliveries), (b"bob", 2))
        self.assertEqual(pending.delivered_at, ours.pending[(2, 0)].delivered_at)

    async def test_wait_is_acknowledged_by_a_live_replica(self):
        await self.start_replica()
        await self.on_master("SET", "k", "v")
        self.assertEqual(await self.on_master("WAIT", "1", "2000"), b":1\r\n")

    async def test_relative_expiry_matches_on_the_replica(self):
        replica = await self.start_replica()
        await self.on_master("SET", "k", "v", "EX", "100")
        await self.until(lambda: replica.deps.store.get(b"k") is not None)
        expected = self.master.deps.store.get(b"k").expires_at
        self.assertEqual(replica.deps.store.get(b"k").expires_at, expected)
