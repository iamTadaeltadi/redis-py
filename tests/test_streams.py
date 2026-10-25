import asyncio
import unittest

from app.errors import RedisError
from app.store import Stream
from tests.helpers import CommandTestCase


class StreamStructureTests(unittest.TestCase):
    def test_explicit_ids_must_increase(self):
        stream = Stream()
        self.assertEqual(stream.add(b"1-1", [b"a", b"1"]), (1, 1))
        self.assertEqual(stream.add(b"1-2", [b"a", b"2"]), (1, 2))
        with self.assertRaises(RedisError):
            stream.add(b"1-2", [b"a", b"3"])
        with self.assertRaises(RedisError):
            stream.add(b"0-5", [b"a", b"3"])

    def test_zero_id_is_rejected(self):
        with self.assertRaises(RedisError):
            Stream().add(b"0-0", [b"a", b"1"])

    def test_sequence_wildcard(self):
        stream = Stream()
        self.assertEqual(stream.add(b"0-*", []), (0, 1))
        self.assertEqual(stream.add(b"5-*", []), (5, 0))
        self.assertEqual(stream.add(b"5-*", []), (5, 1))

    def test_full_wildcard_is_monotonic(self):
        stream = Stream()
        first = stream.add(b"*", [])
        second = stream.add(b"*", [])
        self.assertLess(first, second)

    def test_malformed_ids(self):
        for spec in (b"abc", b"1-x", b"-1-1", b""):
            with self.assertRaises(RedisError):
                Stream().add(spec, [])

    def test_range_is_inclusive(self):
        stream = Stream()
        for sequence in range(1, 6):
            stream.add(b"1-%d" % sequence, [])
        ids = [entry_id for entry_id, _ in stream.range((1, 2), (1, 4))]
        self.assertEqual(ids, [(1, 2), (1, 3), (1, 4)])
        self.assertEqual(len(stream.range((1, 2), (1, 4), count=2)), 2)
        newest = stream.range((0, 0), (9, 9), reverse=True)[0][0]
        self.assertEqual(newest, (1, 5))

    def test_after_is_exclusive(self):
        stream = Stream()
        stream.add(b"1-1", [])
        stream.add(b"2-1", [])
        self.assertEqual([entry_id for entry_id, _ in stream.after((1, 1))], [(2, 1)])
        self.assertEqual(stream.after((2, 1)), [])


class StreamCommandTests(CommandTestCase):
    async def test_xadd_and_xrange(self):
        self.assertEqual(await self.cmd("XADD", "s", "1-1", "temp", "20"), b"1-1")
        self.assertEqual(await self.cmd("XADD", "s", "1-*", "temp", "21"), b"1-2")
        self.assertEqual(await self.cmd("TYPE", "s"), "stream")
        self.assertEqual(
            await self.cmd("XRANGE", "s", "-", "+"),
            [[b"1-1", [b"temp", b"20"]], [b"1-2", [b"temp", b"21"]]],
        )
        self.assertEqual(await self.cmd("XRANGE", "s", "(1-1", "+"), [[b"1-2", [b"temp", b"21"]]])
        self.assertEqual(len(await self.cmd("XRANGE", "s", "1", "1", "COUNT", "1")), 1)
        self.assertEqual((await self.cmd("XREVRANGE", "s", "+", "-"))[0][0], b"1-2")
        self.assertEqual(await self.cmd("XRANGE", "missing", "-", "+"), [])

    async def test_xadd_errors(self):
        await self.cmd("XADD", "s", "1-1", "a", "1")
        self.assertError(await self.cmd("XADD", "s", "1-1", "a", "1"), "ERR The ID specified in XADD is equal")
        self.assertError(await self.cmd("XADD", "s", "0-0", "a", "1"), "ERR The ID specified in XADD must be greater")
        self.assertError(await self.cmd("XADD", "s", "2-1", "a"), "ERR wrong number of arguments")
        self.assertError(await self.cmd("XADD", "fresh", "0-0", "a", "1"), "ERR The ID specified")
        self.assertEqual(await self.cmd("EXISTS", "fresh"), 0)

    async def test_xadd_auto_id(self):
        entry_id = await self.cmd("XADD", "s", "*", "a", "1")
        milliseconds, sequence = entry_id.split(b"-")
        self.assertTrue(milliseconds.isdigit() and sequence.isdigit())

    async def test_xadd_options(self):
        self.assertIsNone(await self.cmd("XADD", "s", "NOMKSTREAM", "1-1", "a", "1"))
        for sequence in range(1, 6):
            await self.cmd("XADD", "s", "MAXLEN", "3", "1-%d" % sequence, "a", "1")
        self.assertEqual(await self.cmd("XLEN", "s"), 3)

    async def test_xlen_xdel_and_xtrim(self):
        for sequence in range(1, 6):
            await self.cmd("XADD", "s", "1-%d" % sequence, "a", "1")
        self.assertEqual(await self.cmd("XLEN", "s"), 5)
        self.assertEqual(await self.cmd("XDEL", "s", "1-1", "9-9"), 1)
        self.assertEqual(await self.cmd("XTRIM", "s", "MAXLEN", "2"), 2)
        self.assertEqual([entry[0] for entry in await self.cmd("XRANGE", "s", "-", "+")], [b"1-4", b"1-5"])
        self.assertEqual(await self.cmd("XLEN", "missing"), 0)
        self.assertError(await self.cmd("XADD", "s", "1-5", "a", "1"), "ERR The ID specified in XADD is equal")

    async def test_xread(self):
        await self.cmd("XADD", "a", "1-1", "k", "v1")
        await self.cmd("XADD", "a", "1-2", "k", "v2")
        await self.cmd("XADD", "b", "5-1", "k", "v3")
        reply = await self.cmd("XREAD", "STREAMS", "a", "b", "1-1", "0-0")
        self.assertEqual(reply, [[b"a", [[b"1-2", [b"k", b"v2"]]]], [b"b", [[b"5-1", [b"k", b"v3"]]]]])
        self.assertIsNone(await self.cmd("XREAD", "STREAMS", "a", "1-2"))
        limited = await self.cmd("XREAD", "COUNT", "1", "STREAMS", "a", "0")
        self.assertEqual(len(limited[0][1]), 1)
        self.assertError(await self.cmd("XREAD", "STREAMS", "a", "b", "0"), "ERR Unbalanced")

    async def test_xread_block_times_out(self):
        self.assertIsNone(await self.cmd("XREAD", "BLOCK", "20", "STREAMS", "s", "$"))

    async def test_xread_block_wakes_all_readers(self):
        readers = [
            asyncio.create_task(
                self.cmd("XREAD", "BLOCK", "0", "STREAMS", "s", "$", client=self.new_client())
            )
            for _ in range(2)
        ]
        await asyncio.sleep(0.01)
        await self.cmd("XADD", "s", "7-1", "k", "v")
        for reader in readers:
            reply = await asyncio.wait_for(reader, 1)
            self.assertEqual(reply, [[b"s", [[b"7-1", [b"k", b"v"]]]]])

    async def test_wrong_type(self):
        await self.cmd("SET", "k", "v")
        self.assertError(await self.cmd("XADD", "k", "1-1", "a", "1"), "WRONGTYPE")
