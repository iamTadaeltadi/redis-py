from app.command import COMMANDS
from app.errors import QuitSignal
from tests.helpers import CommandTestCase


class ConnectionTests(CommandTestCase):
    async def test_ping(self):
        self.assertEqual(await self.cmd("PING"), "PONG")

    async def test_ping_with_message(self):
        self.assertEqual(await self.cmd("PING", "hello"), b"hello")

    async def test_echo(self):
        self.assertEqual(await self.cmd("ECHO", "hey"), b"hey")

    async def test_command_names_are_case_insensitive(self):
        self.assertEqual(await self.cmd("pInG"), "PONG")

    async def test_unknown_command(self):
        self.assertError(await self.cmd("NOPE", "a"), "ERR unknown command 'NOPE'")

    async def test_wrong_number_of_arguments(self):
        self.assertError(await self.cmd("ECHO"), "ERR wrong number of arguments for 'echo'")

    async def test_empty_command(self):
        self.assertError(await self.cmd(), "ERR empty command")

    async def test_quit_raises_signal(self):
        with self.assertRaises(QuitSignal):
            await self.raw("QUIT")

    def test_registry_knows_registered_commands(self):
        self.assertIn(b"ping", COMMANDS)
        self.assertTrue(COMMANDS[b"echo"].accepts(2))
        self.assertFalse(COMMANDS[b"echo"].accepts(3))

    async def test_select_only_supports_database_zero(self):
        self.assertEqual(await self.cmd("SELECT", "0"), "OK")
        self.assertError(await self.cmd("SELECT", "1"), "ERR DB index is out of range")

    async def test_client_name(self):
        self.assertIsNone(await self.cmd("CLIENT", "GETNAME"))
        self.assertEqual(await self.cmd("CLIENT", "SETNAME", "worker"), "OK")
        self.assertEqual(await self.cmd("CLIENT", "GETNAME"), b"worker")
        self.assertEqual(await self.cmd("CLIENT", "ID"), self.client.id)

    async def test_hello_describes_server(self):
        reply = await self.cmd("HELLO")
        self.assertEqual(reply[:2], [b"server", b"redis"])
        self.assertEqual(reply[reply.index(b"role") + 1], b"master")
        self.assertError(await self.cmd("HELLO", "3"), "NOPROTO")

    async def test_command_count_matches_registry(self):
        self.assertEqual(await self.cmd("COMMAND", "COUNT"), len(COMMANDS))
        self.assertIn(b"get", await self.cmd("COMMAND", "LIST"))

    async def test_time_returns_seconds_and_microseconds(self):
        seconds, microseconds = await self.cmd("TIME")
        self.assertTrue(seconds.isdigit() and microseconds.isdigit())
