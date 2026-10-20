from tests.helpers import CommandTestCase


class BitTests(CommandTestCase):
    async def test_setbit_and_getbit(self):
        self.assertEqual(await self.cmd("SETBIT", "b", "7", "1"), 0)
        self.assertEqual(await self.cmd("SETBIT", "b", "7", "0"), 1)
        self.assertEqual(await self.cmd("SETBIT", "b", "1", "1"), 0)
        self.assertEqual(await self.cmd("GET", "b"), b"\x40")
        self.assertEqual(await self.cmd("GETBIT", "b", "1"), 1)
        self.assertEqual(await self.cmd("GETBIT", "b", "0"), 0)
        self.assertEqual(await self.cmd("GETBIT", "b", "100"), 0)
        self.assertEqual(await self.cmd("GETBIT", "missing", "3"), 0)

    async def test_setbit_grows_the_string(self):
        await self.cmd("SETBIT", "b", "23", "1")
        self.assertEqual(await self.cmd("GET", "b"), b"\x00\x00\x01")

    async def test_setbit_validates_arguments(self):
        self.assertError(await self.cmd("SETBIT", "b", "-1", "1"), "ERR bit offset is not an integer")
        self.assertError(await self.cmd("SETBIT", "b", "0", "2"), "ERR bit is not an integer")

    async def test_bitcount(self):
        await self.cmd("SET", "s", "foobar")
        self.assertEqual(await self.cmd("BITCOUNT", "s"), 26)
        self.assertEqual(await self.cmd("BITCOUNT", "s", "0", "0"), 4)
        self.assertEqual(await self.cmd("BITCOUNT", "s", "1", "1"), 6)
        self.assertEqual(await self.cmd("BITCOUNT", "s", "-2", "-1"), 7)
        self.assertEqual(await self.cmd("BITCOUNT", "s", "5", "30", "BIT"), 17)
        self.assertEqual(await self.cmd("BITCOUNT", "missing"), 0)
        self.assertError(await self.cmd("BITCOUNT", "s", "0"), "ERR syntax error")

    async def test_bitop(self):
        await self.cmd("SET", "a", b"\xff\x0f")
        await self.cmd("SET", "b", b"\x0f")
        self.assertEqual(await self.cmd("BITOP", "AND", "dest", "a", "b"), 2)
        self.assertEqual(await self.cmd("GET", "dest"), b"\x0f\x00")
        await self.cmd("BITOP", "OR", "dest", "a", "b")
        self.assertEqual(await self.cmd("GET", "dest"), b"\xff\x0f")
        await self.cmd("BITOP", "XOR", "dest", "a", "b")
        self.assertEqual(await self.cmd("GET", "dest"), b"\xf0\x0f")
        await self.cmd("BITOP", "NOT", "dest", "b")
        self.assertEqual(await self.cmd("GET", "dest"), b"\xf0")
        self.assertError(await self.cmd("BITOP", "NOT", "dest", "a", "b"), "ERR BITOP NOT")
        self.assertError(await self.cmd("BITOP", "NAND", "dest", "a"), "ERR syntax error")

    async def test_bitpos(self):
        await self.cmd("SET", "s", b"\xff\xf0\x00")
        self.assertEqual(await self.cmd("BITPOS", "s", "0"), 12)
        self.assertEqual(await self.cmd("BITPOS", "s", "1"), 0)
        self.assertEqual(await self.cmd("BITPOS", "s", "1", "2"), -1)
        await self.cmd("SET", "ones", b"\xff\xff")
        self.assertEqual(await self.cmd("BITPOS", "ones", "0"), 16)
        self.assertEqual(await self.cmd("BITPOS", "ones", "0", "0", "-1"), -1)
        self.assertEqual(await self.cmd("BITPOS", "missing", "1"), -1)
        self.assertEqual(await self.cmd("BITPOS", "missing", "0"), 0)
