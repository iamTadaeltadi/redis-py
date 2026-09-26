from app.util import now_ms
from tests.helpers import CommandTestCase


class SetGetTests(CommandTestCase):
    async def test_set_and_get(self):
        self.assertEqual(await self.cmd("SET", "k", "v"), "OK")
        self.assertEqual(await self.cmd("GET", "k"), b"v")

    async def test_get_missing_key(self):
        self.assertIsNone(await self.cmd("GET", "missing"))

    async def test_set_overwrites_and_clears_ttl(self):
        await self.cmd("SET", "k", "1", "EX", "100")
        await self.cmd("SET", "k", "2")
        self.assertIsNone(self.deps.store.get(b"k").expires_at)

    async def test_set_with_px(self):
        before = now_ms()
        await self.cmd("SET", "k", "v", "px", "5000")
        expires_at = self.deps.store.get(b"k").expires_at
        self.assertTrue(before + 5000 <= expires_at <= now_ms() + 5000)

    async def test_set_with_ex(self):
        before = now_ms()
        await self.cmd("SET", "k", "v", "EX", "10")
        self.assertGreaterEqual(self.deps.store.get(b"k").expires_at, before + 10000)

    async def test_expired_value_is_gone(self):
        await self.cmd("SET", "k", "v", "PXAT", now_ms() - 1)
        self.assertIsNone(await self.cmd("GET", "k"))

    async def test_set_rejects_bad_expiry(self):
        self.assertError(await self.cmd("SET", "k", "v", "EX", "0"), "ERR invalid expire time")
        self.assertError(await self.cmd("SET", "k", "v", "EX", "abc"), "ERR value is not an integer")
        self.assertError(await self.cmd("SET", "k", "v", "EX"), "ERR syntax error")
        self.assertError(await self.cmd("SET", "k", "v", "BOGUS"), "ERR syntax error")

    async def test_set_nx(self):
        self.assertEqual(await self.cmd("SET", "k", "1", "NX"), "OK")
        self.assertIsNone(await self.cmd("SET", "k", "2", "NX"))
        self.assertEqual(await self.cmd("GET", "k"), b"1")

    async def test_set_xx(self):
        self.assertIsNone(await self.cmd("SET", "k", "1", "XX"))
        await self.cmd("SET", "k", "1")
        self.assertEqual(await self.cmd("SET", "k", "2", "XX"), "OK")
        self.assertEqual(await self.cmd("GET", "k"), b"2")

    async def test_set_get_returns_previous_value(self):
        self.assertIsNone(await self.cmd("SET", "k", "1", "GET"))
        self.assertEqual(await self.cmd("SET", "k", "2", "GET"), b"1")

    async def test_set_keepttl(self):
        await self.cmd("SET", "k", "1", "EX", "100")
        deadline = self.deps.store.get(b"k").expires_at
        await self.cmd("SET", "k", "2", "KEEPTTL")
        self.assertEqual(self.deps.store.get(b"k").expires_at, deadline)

    async def test_set_rejects_conflicting_flags(self):
        self.assertError(await self.cmd("SET", "k", "v", "NX", "XX"), "ERR syntax error")
        self.assertError(await self.cmd("SET", "k", "v", "EX", "1", "KEEPTTL"), "ERR syntax error")


class CounterTests(CommandTestCase):
    async def test_incr_creates_and_increments(self):
        self.assertEqual(await self.cmd("INCR", "n"), 1)
        self.assertEqual(await self.cmd("INCR", "n"), 2)
        self.assertEqual(await self.cmd("DECR", "n"), 1)

    async def test_incr_rejects_non_integers(self):
        await self.cmd("SET", "n", "abc")
        self.assertError(await self.cmd("INCR", "n"), "ERR value is not an integer")

    async def test_incr_overflow(self):
        await self.cmd("SET", "n", "9223372036854775807")
        self.assertError(await self.cmd("INCR", "n"), "ERR increment or decrement would overflow")

    async def test_incr_keeps_ttl(self):
        await self.cmd("SET", "n", "1", "EX", "100")
        await self.cmd("INCR", "n")
        self.assertIsNotNone(self.deps.store.get(b"n").expires_at)

    async def test_incrby_and_decrby(self):
        self.assertEqual(await self.cmd("INCRBY", "n", "10"), 10)
        self.assertEqual(await self.cmd("DECRBY", "n", "3"), 7)
        self.assertEqual(await self.cmd("INCRBY", "n", "-7"), 0)

    async def test_incrbyfloat(self):
        self.assertEqual(await self.cmd("INCRBYFLOAT", "f", "1.5"), b"1.5")
        self.assertEqual(await self.cmd("INCRBYFLOAT", "f", "1.5"), b"3")
        self.assertError(await self.cmd("INCRBYFLOAT", "f", "abc"), "ERR value is not a valid float")


class StringCommandTests(CommandTestCase):
    async def test_append_and_strlen(self):
        self.assertEqual(await self.cmd("APPEND", "s", "Hello"), 5)
        self.assertEqual(await self.cmd("APPEND", "s", " World"), 11)
        self.assertEqual(await self.cmd("STRLEN", "s"), 11)
        self.assertEqual(await self.cmd("STRLEN", "missing"), 0)

    async def test_mset_and_mget(self):
        self.assertEqual(await self.cmd("MSET", "a", "1", "b", "2"), "OK")
        self.assertEqual(await self.cmd("MGET", "a", "missing", "b"), [b"1", None, b"2"])
        self.assertError(await self.cmd("MSET", "a", "1", "b"), "ERR wrong number of arguments")

    async def test_msetnx_is_all_or_nothing(self):
        self.assertEqual(await self.cmd("MSETNX", "a", "1", "b", "2"), 1)
        self.assertEqual(await self.cmd("MSETNX", "b", "9", "c", "3"), 0)
        self.assertIsNone(await self.cmd("GET", "c"))

    async def test_setnx(self):
        self.assertEqual(await self.cmd("SETNX", "k", "1"), 1)
        self.assertEqual(await self.cmd("SETNX", "k", "2"), 0)

    async def test_setex_and_psetex(self):
        await self.cmd("SETEX", "a", "10", "v")
        await self.cmd("PSETEX", "b", "10000", "v")
        self.assertIsNotNone(self.deps.store.get(b"a").expires_at)
        self.assertIsNotNone(self.deps.store.get(b"b").expires_at)
        self.assertError(await self.cmd("SETEX", "a", "0", "v"), "ERR invalid expire time")

    async def test_getset_and_getdel(self):
        self.assertIsNone(await self.cmd("GETSET", "k", "1"))
        self.assertEqual(await self.cmd("GETSET", "k", "2"), b"1")
        self.assertEqual(await self.cmd("GETDEL", "k"), b"2")
        self.assertIsNone(await self.cmd("GET", "k"))

    async def test_getex(self):
        await self.cmd("SET", "k", "v")
        self.assertEqual(await self.cmd("GETEX", "k", "EX", "100"), b"v")
        self.assertIsNotNone(self.deps.store.get(b"k").expires_at)
        self.assertEqual(await self.cmd("GETEX", "k", "PERSIST"), b"v")
        self.assertIsNone(self.deps.store.get(b"k").expires_at)
        self.assertError(await self.cmd("GETEX", "k", "BOGUS"), "ERR syntax error")

    async def test_getrange(self):
        await self.cmd("SET", "s", "This is a string")
        self.assertEqual(await self.cmd("GETRANGE", "s", "0", "3"), b"This")
        self.assertEqual(await self.cmd("GETRANGE", "s", "-3", "-1"), b"ing")
        self.assertEqual(await self.cmd("GETRANGE", "s", "10", "100"), b"string")
        self.assertEqual(await self.cmd("GETRANGE", "s", "5", "2"), b"")

    async def test_setrange_pads_with_zero_bytes(self):
        self.assertEqual(await self.cmd("SETRANGE", "s", "3", "ab"), 5)
        self.assertEqual(await self.cmd("GET", "s"), b"\x00\x00\x00ab")
        await self.cmd("SET", "t", "Hello World")
        await self.cmd("SETRANGE", "t", "6", "Redis")
        self.assertEqual(await self.cmd("GET", "t"), b"Hello Redis")
