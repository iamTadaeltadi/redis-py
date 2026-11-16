from tests.helpers import CommandTestCase


class InfoTests(CommandTestCase):
    async def info(self, *sections):
        text = (await self.cmd("INFO", *sections)).decode()
        return dict(line.split(":", 1) for line in text.split("\r\n") if ":" in line)

    async def test_replication_section(self):
        fields = await self.info("replication")
        self.assertEqual(fields["role"], "master")
        self.assertEqual(fields["master_replid"], self.deps.config.replica_id)
        self.assertEqual(fields["master_repl_offset"], "0")

    async def test_unknown_section_is_empty(self):
        self.assertEqual(await self.cmd("INFO", "nonsense"), b"")


class ConfigCommandTests(CommandTestCase):
    async def test_get_single_parameter(self):
        self.assertEqual(await self.cmd("CONFIG", "GET", "dir"), [b"dir", self.deps.config.dir.encode()])
        self.assertEqual(await self.cmd("CONFIG", "GET", "dbfilename"), [b"dbfilename", b"dump.rdb"])
        self.assertEqual(await self.cmd("CONFIG", "GET", "APPENDONLY"), [b"appendonly", b"no"])

    async def test_get_supports_patterns_and_multiple_names(self):
        reply = await self.cmd("CONFIG", "GET", "append*")
        self.assertEqual(reply[0::2], [b"appendonly", b"appenddirname", b"appendfilename", b"appendfsync"])
        self.assertEqual(await self.cmd("CONFIG", "GET", "port", "nope"), [b"port", b"6379"])
        self.assertEqual(await self.cmd("CONFIG", "GET", "nope"), [])

    async def test_set_updates_runtime_options(self):
        self.assertEqual(await self.cmd("CONFIG", "SET", "appendfsync", "always"), "OK")
        self.assertEqual(self.deps.config.aof.append_fsync, "always")
        self.assertError(await self.cmd("CONFIG", "SET", "port", "1"), "ERR Unknown option")
        self.assertError(await self.cmd("CONFIG", "BOGUS", "x"), "ERR unknown subcommand")

    async def test_set_requirepass_protects_new_connections(self):
        await self.cmd("CONFIG", "SET", "requirepass", "pw")
        fresh = self.new_client()
        self.assertError(await self.cmd("PING", client=fresh), "NOAUTH")
        self.assertEqual(await self.cmd("AUTH", "pw", client=fresh), "OK")
