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
