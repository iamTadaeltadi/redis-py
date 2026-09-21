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
