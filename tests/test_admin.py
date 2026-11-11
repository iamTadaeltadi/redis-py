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
