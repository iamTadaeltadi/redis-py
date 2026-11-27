import unittest

from app.command.keyspec import BOTH, KEY_SPECS, KEYLESS, MOVABLE, READ, WRITE, key_range, keys_of
from app.command.registry import COMMANDS
from tests.helpers import CommandTestCase, to_args


def keys(*args):
    return keys_of(to_args(args))


class KeySpecTests(unittest.TestCase):
    def test_every_command_is_classified_once(self):
        with_keys = set(KEY_SPECS) | set(MOVABLE)
        self.assertEqual(with_keys & KEYLESS, set())
        self.assertEqual(with_keys | KEYLESS, set(COMMANDS))

    def test_write_commands_never_use_read_only_keys(self):
        for name, specs in KEY_SPECS.items():
            accesses = {access for _, _, _, access in specs}
            if COMMANDS[name].write:
                self.assertTrue(accesses & {WRITE, BOTH}, name)
            else:
                self.assertEqual(accesses, {READ}, name)

    def test_single_key(self):
        self.assertEqual(keys("GET", "k"), [(b"k", READ)])
        self.assertEqual(keys("SET", "k", "v", "EX", "10"), [(b"k", WRITE)])
        self.assertEqual(keys("INCR", "k"), [(b"k", BOTH)])

    def test_every_argument_is_a_key(self):
        self.assertEqual(keys("DEL", "a", "b", "c"), [(b"a", WRITE), (b"b", WRITE), (b"c", WRITE)])
        self.assertEqual(keys("MGET", "a", "b"), [(b"a", READ), (b"b", READ)])

    def test_stepped_and_trailing_arguments(self):
        self.assertEqual(keys("MSET", "a", "1", "b", "2"), [(b"a", WRITE), (b"b", WRITE)])
        self.assertEqual(keys("BLPOP", "a", "b", "0"), [(b"a", BOTH), (b"b", BOTH)])

    def test_source_and_destination(self):
        self.assertEqual(keys("COPY", "src", "dst", "DB", "1"), [(b"src", READ), (b"dst", WRITE)])
        self.assertEqual(keys("RENAME", "a", "b"), [(b"a", BOTH), (b"b", WRITE)])
        self.assertEqual(keys("LMOVE", "a", "b", "LEFT", "RIGHT"), [(b"a", BOTH), (b"b", WRITE)])
        self.assertEqual(
            keys("SINTERSTORE", "dst", "a", "b"), [(b"dst", WRITE), (b"a", READ), (b"b", READ)]
        )
        self.assertEqual(keys("BITOP", "AND", "dst", "a", "b"), [(b"dst", WRITE), (b"a", READ), (b"b", READ)])

    def test_keys_after_a_subcommand(self):
        self.assertEqual(keys("XGROUP", "CREATE", "s", "g", "$"), [(b"s", WRITE)])
        self.assertEqual(keys("XINFO", "STREAM", "s"), [(b"s", READ)])
        self.assertEqual(keys("XGROUP", "HELP"), [])

    def test_stream_reads_find_keys_after_the_streams_keyword(self):
        self.assertEqual(
            keys("XREAD", "COUNT", "2", "STREAMS", "a", "b", "0", "0"), [(b"a", READ), (b"b", READ)]
        )
        self.assertEqual(
            keys("XREADGROUP", "GROUP", "streams", "streams", "STREAMS", "a", ">"), [(b"a", BOTH)]
        )
        self.assertEqual(keys("XREAD", "COUNT", "2"), [])

    def test_keyless_commands(self):
        self.assertEqual(keys("PING"), [])
        self.assertEqual(keys("PUBLISH", "channel", "message"), [])
        self.assertEqual(keys("SWAPDB", "0", "1"), [])

    def test_key_range_for_command_info(self):
        self.assertEqual(key_range(b"get"), (1, 1, 1))
        self.assertEqual(key_range(b"mset"), (1, -1, 2))
        self.assertEqual(key_range(b"sinterstore"), (1, -1, 1))
        self.assertEqual(key_range(b"ping"), (0, 0, 0))


class CommandGetKeysTests(CommandTestCase):
    async def test_getkeys(self):
        self.assertEqual(await self.cmd("COMMAND", "GETKEYS", "MSET", "a", "1", "b", "2"), [b"a", b"b"])
        self.assertEqual(await self.cmd("COMMAND", "GETKEYS", "LMOVE", "a", "b", "LEFT", "LEFT"), [b"a", b"b"])
        self.assertEqual(
            await self.cmd("COMMAND", "GETKEYS", "XREAD", "STREAMS", "s", "t", "0", "0"), [b"s", b"t"]
        )

    async def test_getkeys_errors(self):
        self.assertError(await self.cmd("COMMAND", "GETKEYS", "NOPE", "a"), "ERR Invalid command specified")
        self.assertError(await self.cmd("COMMAND", "GETKEYS", "GET"), "ERR Invalid number of arguments")
        self.assertError(await self.cmd("COMMAND", "GETKEYS", "PING"), "ERR The command has no key arguments")
        self.assertError(await self.cmd("COMMAND", "GETKEYS"), "ERR Invalid command specified")

    async def test_command_info_includes_key_positions(self):
        rows = {row[0]: row for row in await self.cmd("COMMAND")}
        self.assertEqual(rows[b"get"], [b"get", 2, [b"readonly"], 1, 1, 1])
        self.assertEqual(rows[b"mset"], [b"mset", -3, [b"write"], 1, -1, 2])
        self.assertEqual(rows[b"ping"][3:], [0, 0, 0])
