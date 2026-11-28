import unittest

from app.command.categories import CATEGORIES, categories_of, commands_in
from app.command.registry import COMMANDS
from tests.helpers import CommandTestCase


class CategoryTests(unittest.TestCase):
    def test_commands_remember_their_group(self):
        self.assertEqual(COMMANDS[b"get"].group, "strings")
        self.assertEqual(COMMANDS[b"xreadgroup"].group, "streams")
        self.assertEqual(COMMANDS[b"flushall"].group, "keys")

    def test_data_commands(self):
        self.assertEqual(categories_of(b"get"), {"string", "read"})
        self.assertEqual(categories_of(b"lpush"), {"list", "write"})
        self.assertEqual(categories_of(b"zadd"), {"sortedset", "write"})
        self.assertEqual(categories_of(b"blpop"), {"list", "write", "blocking"})
        self.assertEqual(categories_of(b"xread"), {"stream", "read", "blocking"})

    def test_admin_and_dangerous_commands(self):
        self.assertEqual(categories_of(b"config"), {"admin", "dangerous"})
        self.assertEqual(categories_of(b"acl"), {"admin", "dangerous"})
        self.assertEqual(categories_of(b"flushall"), {"keyspace", "write", "dangerous"})
        self.assertEqual(categories_of(b"keys"), {"keyspace", "dangerous"})

    def test_connection_commands(self):
        self.assertEqual(categories_of(b"ping"), {"connection"})
        self.assertEqual(categories_of(b"auth"), {"connection"})
        self.assertEqual(categories_of(b"wait"), {"connection", "blocking"})

    def test_every_category_has_commands_and_every_command_resolves(self):
        for category in CATEGORIES:
            self.assertTrue(commands_in(category), category)
        for name in COMMANDS:
            self.assertTrue(categories_of(name) <= set(CATEGORIES), name)

    def test_read_and_write_never_overlap(self):
        self.assertEqual(set(commands_in("read")) & set(commands_in("write")), set())
        self.assertIn(b"get", commands_in("read"))
        self.assertIn(b"set", commands_in("write"))


class LoadedCommandsTests(CommandTestCase):
    async def test_table_matches_registered_commands(self):
        self.assertEqual(len(await self.cmd("ACL", "CAT", "write")), sum(spec.write for spec in COMMANDS.values()))
