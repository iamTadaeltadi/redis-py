from tests.helpers import CommandTestCase


class HashTests(CommandTestCase):
    async def test_hset_and_hget(self):
        self.assertEqual(await self.cmd("HSET", "h", "a", "1", "b", "2"), 2)
        self.assertEqual(await self.cmd("HSET", "h", "a", "9", "c", "3"), 1)
        self.assertEqual(await self.cmd("HGET", "h", "a"), b"9")
        self.assertIsNone(await self.cmd("HGET", "h", "zzz"))
        self.assertIsNone(await self.cmd("HGET", "missing", "a"))
        self.assertEqual(await self.cmd("TYPE", "h"), "hash")

    async def test_hset_requires_pairs(self):
        self.assertError(await self.cmd("HSET", "h", "a", "1", "b"), "ERR wrong number of arguments")

    async def test_hgetall_keeps_insertion_order(self):
        await self.cmd("HSET", "h", "b", "2", "a", "1")
        self.assertEqual(await self.cmd("HGETALL", "h"), [b"b", b"2", b"a", b"1"])
        self.assertEqual(await self.cmd("HGETALL", "missing"), [])

    async def test_hdel_removes_empty_hash(self):
        await self.cmd("HSET", "h", "a", "1", "b", "2")
        self.assertEqual(await self.cmd("HDEL", "h", "a", "zzz"), 1)
        self.assertEqual(await self.cmd("HLEN", "h"), 1)
        self.assertEqual(await self.cmd("HDEL", "h", "b"), 1)
        self.assertEqual(await self.cmd("EXISTS", "h"), 0)

    async def test_hexists_and_hlen(self):
        await self.cmd("HSET", "h", "a", "1")
        self.assertEqual(await self.cmd("HEXISTS", "h", "a"), 1)
        self.assertEqual(await self.cmd("HEXISTS", "h", "b"), 0)
        self.assertEqual(await self.cmd("HLEN", "missing"), 0)

    async def test_hkeys_hvals_and_hmget(self):
        await self.cmd("HMSET", "h", "a", "1", "b", "2")
        self.assertEqual(await self.cmd("HKEYS", "h"), [b"a", b"b"])
        self.assertEqual(await self.cmd("HVALS", "h"), [b"1", b"2"])
        self.assertEqual(await self.cmd("HMGET", "h", "a", "zzz", "b"), [b"1", None, b"2"])

    async def test_hincrby(self):
        self.assertEqual(await self.cmd("HINCRBY", "h", "n", "5"), 5)
        self.assertEqual(await self.cmd("HINCRBY", "h", "n", "-2"), 3)
        await self.cmd("HSET", "h", "s", "text")
        self.assertError(await self.cmd("HINCRBY", "h", "s", "1"), "ERR hash value is not an integer")

    async def test_hincrbyfloat(self):
        self.assertEqual(await self.cmd("HINCRBYFLOAT", "h", "f", "1.25"), b"1.25")
        self.assertEqual(await self.cmd("HINCRBYFLOAT", "h", "f", "0.75"), b"2")

    async def test_hsetnx_and_hstrlen(self):
        self.assertEqual(await self.cmd("HSETNX", "h", "a", "hello"), 1)
        self.assertEqual(await self.cmd("HSETNX", "h", "a", "other"), 0)
        self.assertEqual(await self.cmd("HSTRLEN", "h", "a"), 5)
        self.assertEqual(await self.cmd("HSTRLEN", "h", "zzz"), 0)

    async def test_wrong_type(self):
        await self.cmd("SET", "s", "v")
        self.assertError(await self.cmd("HSET", "s", "a", "1"), "WRONGTYPE")
        self.assertError(await self.cmd("HGETALL", "s"), "WRONGTYPE")
