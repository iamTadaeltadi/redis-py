from tests.helpers import CommandTestCase


class SetTests(CommandTestCase):
    async def test_sadd_and_smembers(self):
        self.assertEqual(await self.cmd("SADD", "s", "a", "b", "a"), 2)
        self.assertEqual(await self.cmd("SADD", "s", "b", "c"), 1)
        self.assertEqual(await self.cmd("SMEMBERS", "s"), [b"a", b"b", b"c"])
        self.assertEqual(await self.cmd("SCARD", "s"), 3)
        self.assertEqual(await self.cmd("TYPE", "s"), "set")

    async def test_srem_removes_empty_set(self):
        await self.cmd("SADD", "s", "a", "b")
        self.assertEqual(await self.cmd("SREM", "s", "a", "zzz"), 1)
        self.assertEqual(await self.cmd("SREM", "s", "b"), 1)
        self.assertEqual(await self.cmd("EXISTS", "s"), 0)
        self.assertEqual(await self.cmd("SREM", "s", "a"), 0)

    async def test_membership(self):
        await self.cmd("SADD", "s", "a", "b")
        self.assertEqual(await self.cmd("SISMEMBER", "s", "a"), 1)
        self.assertEqual(await self.cmd("SISMEMBER", "s", "z"), 0)
        self.assertEqual(await self.cmd("SMISMEMBER", "s", "a", "z", "b"), [1, 0, 1])

    async def test_spop(self):
        await self.cmd("SADD", "s", "a", "b", "c")
        popped = await self.cmd("SPOP", "s")
        self.assertIn(popped, (b"a", b"b", b"c"))
        rest = await self.cmd("SPOP", "s", "10")
        self.assertEqual(sorted(rest + [popped]), [b"a", b"b", b"c"])
        self.assertEqual(await self.cmd("EXISTS", "s"), 0)
        self.assertIsNone(await self.cmd("SPOP", "s"))
        self.assertEqual(await self.cmd("SPOP", "s", "2"), [])

    async def test_srandmember(self):
        await self.cmd("SADD", "s", "a", "b", "c")
        self.assertIn(await self.cmd("SRANDMEMBER", "s"), (b"a", b"b", b"c"))
        self.assertEqual(sorted(await self.cmd("SRANDMEMBER", "s", "10")), [b"a", b"b", b"c"])
        self.assertEqual(len(await self.cmd("SRANDMEMBER", "s", "-7")), 7)
        self.assertEqual(await self.cmd("SCARD", "s"), 3)
        self.assertIsNone(await self.cmd("SRANDMEMBER", "missing"))

    async def test_set_algebra(self):
        await self.cmd("SADD", "a", "1", "2", "3")
        await self.cmd("SADD", "b", "2", "3", "4")
        self.assertEqual(await self.cmd("SUNION", "a", "b"), [b"1", b"2", b"3", b"4"])
        self.assertEqual(await self.cmd("SINTER", "a", "b"), [b"2", b"3"])
        self.assertEqual(await self.cmd("SDIFF", "a", "b"), [b"1"])
        self.assertEqual(await self.cmd("SINTER", "a", "missing"), [])

    async def test_store_variants(self):
        await self.cmd("SADD", "a", "1", "2", "3")
        await self.cmd("SADD", "b", "2", "3", "4")
        self.assertEqual(await self.cmd("SUNIONSTORE", "u", "a", "b"), 4)
        self.assertEqual(await self.cmd("SINTERSTORE", "i", "a", "b"), 2)
        self.assertEqual(await self.cmd("SDIFFSTORE", "d", "a", "b"), 1)
        self.assertEqual(await self.cmd("SMEMBERS", "i"), [b"2", b"3"])
        self.assertEqual(await self.cmd("SINTERSTORE", "i", "a", "missing"), 0)
        self.assertEqual(await self.cmd("EXISTS", "i"), 0)

    async def test_smove(self):
        await self.cmd("SADD", "a", "x")
        self.assertEqual(await self.cmd("SMOVE", "a", "b", "x"), 1)
        self.assertEqual(await self.cmd("SMOVE", "a", "b", "x"), 0)
        self.assertEqual(await self.cmd("SMEMBERS", "b"), [b"x"])
        self.assertEqual(await self.cmd("EXISTS", "a"), 0)

    async def test_wrong_type(self):
        await self.cmd("SET", "s", "v")
        self.assertError(await self.cmd("SADD", "s", "a"), "WRONGTYPE")
        self.assertError(await self.cmd("SUNION", "s"), "WRONGTYPE")
