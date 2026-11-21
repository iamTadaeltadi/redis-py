import os
import tempfile
import unittest

from app.aof import aof
from app.aof.manifest import AofError, find_active_incremental, load_manifest, parse_manifest_line
from app.client import Client
from app.command import execute, replay
from app.config import AofConfig, Config
from app.propagation import encode_command, encode_commands
from app.server import build_deps
from app.util import now_ms
from tests.helpers import CommandTestCase, FakeWriter, decode_all, to_args


class RecordingAof:
    def __init__(self):
        self.writes = []

    def write(self, data):
        self.writes.append(data)


class ManifestTests(unittest.TestCase):
    def test_parse_line(self):
        entry = parse_manifest_line("file appendonly.aof.1.incr.aof seq 1 type i")
        self.assertEqual((entry.filename, entry.sequence, entry.type), ("appendonly.aof.1.incr.aof", 1, "i"))

    def test_rejects_malformed_lines(self):
        for line in ("file a seq 1", "name a seq 1 type i", "file a seq x type i", "file a seq 1 type z"):
            with self.assertRaises(AofError):
                parse_manifest_line(line)

    def test_missing_manifest_is_empty(self):
        self.assertEqual(load_manifest("/nonexistent/manifest"), [])

    def test_active_file_is_the_newest_incremental(self):
        entries = [
            parse_manifest_line("file base.rdb seq 9 type b"),
            parse_manifest_line("file one.aof seq 1 type i"),
            parse_manifest_line("file two.aof seq 2 type i"),
        ]
        self.assertEqual(find_active_incremental(entries).filename, "two.aof")
        with self.assertRaises(AofError):
            find_active_incremental(entries[:1])


class AofFileTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.config = Config(
            dir=self.directory.name, aof=AofConfig(append_only=True, append_fsync="always")
        )

    def test_initialize_creates_manifest_and_log(self):
        aof.initialize(self.config)
        folder = os.path.join(self.directory.name, "appendonlydir")
        self.assertEqual(
            sorted(os.listdir(folder)), ["appendonly.aof.1.incr.aof", "appendonly.aof.manifest"]
        )
        with open(os.path.join(folder, "appendonly.aof.manifest")) as handle:
            self.assertEqual(handle.read(), "file appendonly.aof.1.incr.aof seq 1 type i\n")

    def test_initialize_keeps_existing_manifest(self):
        aof.initialize(self.config)
        with open(aof.manifest_path(self.config), "w") as handle:
            handle.write("file custom.aof seq 4 type i\n")
        aof.initialize(self.config)
        self.assertTrue(aof.active_path(self.config).endswith("custom.aof"))

    def test_appends_survive_reopening(self):
        aof.initialize(self.config)
        for chunk in (b"first", b"second"):
            log = aof.open_aof(self.config)
            log.write(chunk)
            log.close()
        self.assertEqual(aof.read_all(self.config), b"firstsecond")

    def test_disabled_aof_is_not_opened(self):
        self.assertIsNone(aof.open_aof(Config(dir=self.directory.name)))


class PersistenceHookTests(CommandTestCase):
    def setUp(self):
        super().setUp()
        self.log = RecordingAof()
        self.deps.aof = self.log

    def logged(self):
        return decode_all(b"".join(self.log.writes))

    async def test_write_commands_are_logged(self):
        await self.cmd("SET", "k", "v")
        await self.cmd("RPUSH", "l", "a", "b")
        self.assertEqual(
            self.log.writes,
            [encode_command([b"SET", b"k", b"v"]), encode_command([b"RPUSH", b"l", b"a", b"b"])],
        )

    async def test_read_commands_are_not_logged(self):
        await self.cmd("GET", "k")
        await self.cmd("PING")
        await self.cmd("LRANGE", "l", "0", "-1")
        self.assertEqual(self.log.writes, [])

    async def test_failed_commands_are_not_logged(self):
        await self.cmd("SET", "text", "abc")
        self.log.writes.clear()
        self.assertError(await self.cmd("INCR", "text"), "ERR value is not an integer")
        self.assertEqual(self.log.writes, [])

    async def test_transaction_is_logged_as_one_block(self):
        await self.cmd("MULTI")
        await self.cmd("SET", "k", "1")
        await self.cmd("GET", "k")
        await self.cmd("INCR", "k")
        self.assertEqual(self.log.writes, [])
        await self.cmd("EXEC")
        block = encode_commands([[b"MULTI"], [b"SET", b"k", b"1"], [b"INCR", b"k"], [b"EXEC"]])
        self.assertEqual(self.log.writes, [block])

    async def test_select_is_logged_when_the_database_changes(self):
        other = self.new_client()
        await self.cmd("SET", "a", "1")
        await self.cmd("SELECT", "2")
        self.assertEqual(len(self.log.writes), 1)
        await self.cmd("SET", "b", "2")
        await self.cmd("SET", "c", "3")
        await self.cmd("SET", "d", "4", client=other)
        self.assertEqual(
            self.logged(),
            [
                [b"SET", b"a", b"1"],
                [b"SELECT", b"2"],
                [b"SET", b"b", b"2"],
                [b"SET", b"c", b"3"],
                [b"SELECT", b"0"],
                [b"SET", b"d", b"4"],
            ],
        )

    async def test_select_inside_a_transaction_is_logged_in_order(self):
        await self.cmd("MULTI")
        await self.cmd("SET", "a", "1")
        await self.cmd("SELECT", "3")
        await self.cmd("SET", "b", "2")
        await self.cmd("EXEC")
        await self.cmd("SET", "c", "3")
        self.assertEqual(
            self.logged(),
            [
                [b"MULTI"],
                [b"SET", b"a", b"1"],
                [b"SELECT", b"3"],
                [b"SET", b"b", b"2"],
                [b"EXEC"],
                [b"SET", b"c", b"3"],
            ],
        )

    async def test_replaying_the_log_restores_each_database(self):
        await self.cmd("SET", "k", "zero")
        await self.cmd("SELECT", "1")
        await self.cmd("SET", "k", "one")
        await self.cmd("MOVE", "k", "5")
        restored = build_deps()
        await replay(b"".join(self.log.writes), restored)
        self.assertEqual(restored.stores[0].get(b"k").value, b"zero")
        self.assertIsNone(restored.stores[1].get(b"k"))
        self.assertEqual(restored.stores[5].get(b"k").value, b"one")
        self.assertEqual(restored.propagated_db, 1)

    async def test_read_only_and_aborted_transactions_are_not_logged(self):
        await self.cmd("MULTI")
        await self.cmd("GET", "k")
        await self.cmd("EXEC")
        await self.cmd("MULTI")
        await self.cmd("SET", "k", "1")
        await self.cmd("DISCARD")
        await self.cmd("WATCH", "k")
        await self.cmd("SET", "k", "x", client=self.new_client())
        self.log.writes.clear()
        await self.cmd("MULTI")
        await self.cmd("SET", "k", "2")
        self.assertIsNone(await self.cmd("EXEC"))
        self.assertEqual(self.log.writes, [])

    async def test_relative_expiry_is_logged_as_absolute(self):
        before = now_ms()
        await self.cmd("SET", "k", "v", "EX", "100")
        await self.cmd("EXPIRE", "k", "200")
        await self.cmd("SETEX", "s", "100", "v")
        first, second, third = self.logged()
        self.assertEqual(first[:4], [b"SET", b"k", b"v", b"PXAT"])
        self.assertGreaterEqual(int(first[4]), before + 100000)
        self.assertEqual(second[:2], [b"PEXPIREAT", b"k"])
        self.assertGreaterEqual(int(second[2]), before + 200000)
        self.assertEqual(third[:4], [b"SET", b"s", b"v", b"PXAT"])

    async def test_skipped_writes_are_not_logged(self):
        await self.cmd("SET", "k", "v")
        self.log.writes.clear()
        await self.cmd("SET", "k", "other", "NX")
        await self.cmd("EXPIRE", "missing", "10")
        await self.cmd("SPOP", "missing")
        await self.cmd("BLPOP", "missing", "0.01")
        self.assertEqual(self.log.writes, [])

    async def test_non_deterministic_commands_are_rewritten(self):
        await self.cmd("SADD", "s", "only")
        await self.cmd("RPUSH", "q", "job")
        await self.cmd("SET", "f", "1")
        self.log.writes.clear()
        await self.cmd("SPOP", "s")
        await self.cmd("BLPOP", "q", "0")
        await self.cmd("INCRBYFLOAT", "f", "0.5")
        entry_id = await self.cmd("XADD", "x", "*", "a", "1")
        self.assertEqual(
            self.logged(),
            [
                [b"SREM", b"s", b"only"],
                [b"LPOP", b"q"],
                [b"SET", b"f", b"1.5", b"KEEPTTL"],
                [b"XADD", b"x", entry_id, b"a", b"1"],
            ],
        )


class ReplayTests(unittest.IsolatedAsyncioTestCase):
    async def test_replay_rebuilds_state(self):
        data = encode_commands(
            [
                [b"SET", b"k", b"1"],
                [b"MULTI"],
                [b"INCR", b"k"],
                [b"RPUSH", b"l", b"a"],
                [b"EXEC"],
                [b"SET", b"gone", b"v", b"PXAT", b"1"],
            ]
        )
        deps = build_deps()
        self.assertEqual(await replay(data, deps), 6)
        self.assertEqual(deps.store.get(b"k").value, b"2")
        self.assertEqual(list(deps.store.get(b"l").value), [b"a"])
        self.assertIsNone(deps.store.get(b"gone"))

    async def test_replay_stops_at_the_first_bad_command(self):
        data = encode_commands([[b"SET", b"a", b"1"], [b"BOGUS"], [b"SET", b"b", b"2"]])
        deps = build_deps()
        with self.assertLogs("redis", level="WARNING"):
            self.assertEqual(await replay(data, deps), 1)
        self.assertIsNone(deps.store.get(b"b"))

    async def test_replay_ignores_a_truncated_tail(self):
        data = encode_command([b"SET", b"a", b"1"]) + b"*3\r\n$3\r\nSET\r\n$1\r\nb"
        deps = build_deps()
        self.assertEqual(await replay(data, deps), 1)
        self.assertEqual(deps.store.get(b"a").value, b"1")

    async def test_commands_logged_to_disk_restore_the_dataset(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Config(dir=directory, aof=AofConfig(append_only=True, append_fsync="always"))
            aof.initialize(config)
            deps = build_deps(config)
            deps.aof = aof.open_aof(config)
            client = Client(None, FakeWriter())
            client.user = deps.acl.initial_user()
            for command in (
                ("SET", "k", "v"),
                ("HSET", "h", "f", "1"),
                ("ZADD", "z", "1", "a", "2", "b"),
                ("DEL", "k"),
            ):
                await execute(client, to_args(command), deps)
            deps.aof.close()
            restored = build_deps(config)
            self.assertEqual(await replay(aof.read_all(config), restored), 4)
            self.assertIsNone(restored.store.get(b"k"))
            self.assertEqual(restored.store.get(b"h").value, {b"f": b"1"})
            self.assertEqual(len(restored.store.get(b"z").value), 2)
