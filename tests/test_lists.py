import asyncio
import unittest

from app.store import List
from tests.helpers import CommandTestCase


class ListStructureTests(unittest.TestCase):
    def test_rpush_appends_in_order(self):
        values = List()
        self.assertEqual(values.rpush(b"a", b"b", b"c"), 3)
        self.assertEqual(list(values), [b"a", b"b", b"c"])

    def test_lpush_prepends_one_by_one(self):
        values = List([b"c"])
        values.lpush(b"b", b"a")
        self.assertEqual(list(values), [b"a", b"b", b"c"])

    def test_lrange_is_inclusive(self):
        values = List([b"a", b"b", b"c", b"d"])
        self.assertEqual(values.lrange(1, 2), [b"b", b"c"])

    def test_pop_from_both_ends(self):
        values = List([b"a", b"b", b"c", b"d"])
        self.assertEqual(values.lpop(), [b"a"])
        self.assertEqual(values.rpop(2), [b"d", b"c"])
        self.assertEqual(values.lpop(5), [b"b"])
        self.assertEqual(len(values), 0)

    def test_clone_is_independent(self):
        values = List([b"a"])
        copy = values.clone()
        copy.rpush(b"b")
        self.assertEqual(len(values), 1)


class ListCommandTests(CommandTestCase):
    async def test_push_and_range(self):
        self.assertEqual(await self.cmd("RPUSH", "l", "a", "b"), 2)
        self.assertEqual(await self.cmd("LPUSH", "l", "x", "y"), 4)
        self.assertEqual(await self.cmd("LRANGE", "l", "0", "-1"), [b"y", b"x", b"a", b"b"])
        self.assertEqual(await self.cmd("LRANGE", "l", "1", "2"), [b"x", b"a"])
        self.assertEqual(await self.cmd("LRANGE", "l", "-2", "-1"), [b"a", b"b"])
        self.assertEqual(await self.cmd("LRANGE", "l", "5", "9"), [])
        self.assertEqual(await self.cmd("LRANGE", "missing", "0", "-1"), [])

    async def test_llen_and_type(self):
        await self.cmd("RPUSH", "l", "a", "b", "c")
        self.assertEqual(await self.cmd("LLEN", "l"), 3)
        self.assertEqual(await self.cmd("LLEN", "missing"), 0)
        self.assertEqual(await self.cmd("TYPE", "l"), "list")

    async def test_wrong_type(self):
        await self.cmd("SET", "s", "v")
        self.assertError(await self.cmd("RPUSH", "s", "a"), "WRONGTYPE")
        self.assertError(await self.cmd("LRANGE", "s", "0", "-1"), "WRONGTYPE")
        await self.cmd("RPUSH", "l", "a")
        self.assertError(await self.cmd("GET", "l"), "WRONGTYPE")

    async def test_pop(self):
        await self.cmd("RPUSH", "l", "a", "b", "c", "d")
        self.assertEqual(await self.cmd("LPOP", "l"), b"a")
        self.assertEqual(await self.cmd("RPOP", "l"), b"d")
        self.assertEqual(await self.cmd("LPOP", "l", "5"), [b"b", b"c"])
        self.assertEqual(await self.cmd("EXISTS", "l"), 0)
        self.assertIsNone(await self.cmd("LPOP", "l"))
        self.assertIsNone(await self.cmd("LPOP", "l", "2"))
        self.assertError(await self.cmd("LPOP", "l", "-1"), "ERR value is out of range")

    async def test_lindex_and_lset(self):
        await self.cmd("RPUSH", "l", "a", "b", "c")
        self.assertEqual(await self.cmd("LINDEX", "l", "0"), b"a")
        self.assertEqual(await self.cmd("LINDEX", "l", "-1"), b"c")
        self.assertIsNone(await self.cmd("LINDEX", "l", "9"))
        self.assertEqual(await self.cmd("LSET", "l", "1", "B"), "OK")
        self.assertEqual(await self.cmd("LRANGE", "l", "0", "-1"), [b"a", b"B", b"c"])
        self.assertError(await self.cmd("LSET", "l", "9", "x"), "ERR index out of range")
        self.assertError(await self.cmd("LSET", "missing", "0", "x"), "ERR no such key")

    async def test_lrem(self):
        await self.cmd("RPUSH", "l", "a", "b", "a", "c", "a")
        self.assertEqual(await self.cmd("LREM", "l", "1", "a"), 1)
        self.assertEqual(await self.cmd("LRANGE", "l", "0", "-1"), [b"b", b"a", b"c", b"a"])
        self.assertEqual(await self.cmd("LREM", "l", "-1", "a"), 1)
        self.assertEqual(await self.cmd("LRANGE", "l", "0", "-1"), [b"b", b"a", b"c"])
        self.assertEqual(await self.cmd("LREM", "l", "0", "a"), 1)
        self.assertEqual(await self.cmd("LREM", "l", "0", "zzz"), 0)

    async def test_ltrim(self):
        await self.cmd("RPUSH", "l", "a", "b", "c", "d")
        self.assertEqual(await self.cmd("LTRIM", "l", "1", "2"), "OK")
        self.assertEqual(await self.cmd("LRANGE", "l", "0", "-1"), [b"b", b"c"])
        await self.cmd("LTRIM", "l", "5", "9")
        self.assertEqual(await self.cmd("EXISTS", "l"), 0)

    async def test_linsert_and_pushx(self):
        self.assertEqual(await self.cmd("RPUSHX", "l", "a"), 0)
        await self.cmd("RPUSH", "l", "a", "c")
        self.assertEqual(await self.cmd("LINSERT", "l", "BEFORE", "c", "b"), 3)
        self.assertEqual(await self.cmd("LINSERT", "l", "AFTER", "c", "d"), 4)
        self.assertEqual(await self.cmd("LINSERT", "l", "AFTER", "zzz", "x"), -1)
        self.assertEqual(await self.cmd("LPUSHX", "l", "z"), 5)
        self.assertEqual(await self.cmd("LRANGE", "l", "0", "-1"), [b"z", b"a", b"b", b"c", b"d"])

    async def test_lmove_and_rpoplpush(self):
        await self.cmd("RPUSH", "src", "a", "b", "c")
        self.assertEqual(await self.cmd("LMOVE", "src", "dst", "LEFT", "RIGHT"), b"a")
        self.assertEqual(await self.cmd("RPOPLPUSH", "src", "dst"), b"c")
        self.assertEqual(await self.cmd("LRANGE", "dst", "0", "-1"), [b"c", b"a"])
        self.assertEqual(await self.cmd("LMOVE", "src", "src", "LEFT", "RIGHT"), b"b")
        self.assertIsNone(await self.cmd("LMOVE", "missing", "dst", "LEFT", "LEFT"))
        self.assertError(await self.cmd("LMOVE", "src", "dst", "UP", "LEFT"), "ERR syntax error")


class BlockingPopTests(CommandTestCase):
    async def test_returns_immediately_when_data_exists(self):
        await self.cmd("RPUSH", "q", "a", "b")
        self.assertEqual(await self.cmd("BLPOP", "q", "0"), [b"q", b"a"])
        self.assertEqual(await self.cmd("BRPOP", "q", "0"), [b"q", b"b"])

    async def test_times_out(self):
        self.assertIsNone(await self.cmd("BLPOP", "q", "0.02"))

    async def test_checks_keys_in_order(self):
        await self.cmd("RPUSH", "second", "x")
        self.assertEqual(await self.cmd("BLPOP", "first", "second", "0"), [b"second", b"x"])

    async def test_wakes_up_on_push(self):
        waiter = asyncio.create_task(self.cmd("BLPOP", "q", "0", client=self.new_client()))
        await asyncio.sleep(0.01)
        self.assertFalse(waiter.done())
        await self.cmd("RPUSH", "q", "job")
        self.assertEqual(await asyncio.wait_for(waiter, 1), [b"q", b"job"])
        self.assertEqual(await self.cmd("EXISTS", "q"), 0)

    async def test_waiters_are_served_in_arrival_order(self):
        first = asyncio.create_task(self.cmd("BLPOP", "q", "1", client=self.new_client()))
        await asyncio.sleep(0.01)
        second = asyncio.create_task(self.cmd("BLPOP", "q", "1", client=self.new_client()))
        await asyncio.sleep(0.01)
        await self.cmd("RPUSH", "q", "one", "two")
        self.assertEqual(await asyncio.wait_for(first, 1), [b"q", b"one"])
        self.assertEqual(await asyncio.wait_for(second, 1), [b"q", b"two"])

    async def test_rejects_bad_timeouts(self):
        self.assertError(await self.cmd("BLPOP", "q", "abc"), "ERR timeout is not a float")
        self.assertError(await self.cmd("BLPOP", "q", "-1"), "ERR timeout is negative")
