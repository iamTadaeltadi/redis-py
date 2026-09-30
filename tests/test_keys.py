from app.util import now_ms
from tests.helpers import CommandTestCase


class KeyTests(CommandTestCase):
    async def test_del_and_exists(self):
        await self.cmd("MSET", "a", "1", "b", "2")
        self.assertEqual(await self.cmd("EXISTS", "a", "b", "c", "a"), 3)
        self.assertEqual(await self.cmd("DEL", "a", "c"), 1)
        self.assertEqual(await self.cmd("EXISTS", "a"), 0)

    async def test_type(self):
        await self.cmd("SET", "s", "v")
        self.assertEqual(await self.cmd("TYPE", "s"), "string")
        self.assertEqual(await self.cmd("TYPE", "missing"), "none")

    async def test_expire_and_ttl(self):
        await self.cmd("SET", "k", "v")
        self.assertEqual(await self.cmd("TTL", "k"), -1)
        self.assertEqual(await self.cmd("EXPIRE", "k", "100"), 1)
        self.assertIn(await self.cmd("TTL", "k"), (99, 100))
        self.assertTrue(99000 < await self.cmd("PTTL", "k") <= 100000)
        self.assertEqual(await self.cmd("TTL", "missing"), -2)
        self.assertEqual(await self.cmd("EXPIRE", "missing", "100"), 0)

    async def test_expire_in_the_past_deletes(self):
        await self.cmd("SET", "k", "v")
        self.assertEqual(await self.cmd("EXPIRE", "k", "-1"), 1)
        self.assertEqual(await self.cmd("EXISTS", "k"), 0)

    async def test_expire_flags(self):
        await self.cmd("SET", "k", "v")
        self.assertEqual(await self.cmd("EXPIRE", "k", "100", "XX"), 0)
        self.assertEqual(await self.cmd("EXPIRE", "k", "100", "NX"), 1)
        self.assertEqual(await self.cmd("EXPIRE", "k", "200", "NX"), 0)
        self.assertEqual(await self.cmd("EXPIRE", "k", "50", "GT"), 0)
        self.assertEqual(await self.cmd("EXPIRE", "k", "50", "LT"), 1)
        self.assertError(await self.cmd("EXPIRE", "k", "50", "ZZ"), "ERR Unsupported option")

    async def test_absolute_expiry_and_persist(self):
        await self.cmd("SET", "k", "v")
        deadline = now_ms() + 50000
        self.assertEqual(await self.cmd("PEXPIREAT", "k", deadline), 1)
        self.assertEqual(await self.cmd("PEXPIRETIME", "k"), deadline)
        self.assertEqual(await self.cmd("EXPIRETIME", "k"), deadline // 1000)
        self.assertEqual(await self.cmd("PERSIST", "k"), 1)
        self.assertEqual(await self.cmd("PERSIST", "k"), 0)
        self.assertEqual(await self.cmd("EXPIRETIME", "k"), -1)

    async def test_keys_pattern(self):
        await self.cmd("MSET", "user:1", "a", "user:2", "b", "order:1", "c")
        self.assertEqual(sorted(await self.cmd("KEYS", "user:*")), [b"user:1", b"user:2"])
        self.assertEqual(len(await self.cmd("KEYS", "*")), 3)
        self.assertEqual(await self.cmd("KEYS", "nothing*"), [])

    async def test_scan_walks_whole_keyspace(self):
        for index in range(25):
            await self.cmd("SET", "key:%02d" % index, "v")
        seen = []
        cursor = b"0"
        while True:
            cursor, page = await self.cmd("SCAN", cursor, "COUNT", "7")
            seen.extend(page)
            if cursor == b"0":
                break
        self.assertEqual(len(seen), 25)
        self.assertEqual(len(set(seen)), 25)

    async def test_scan_match(self):
        await self.cmd("MSET", "a:1", "x", "b:1", "y")
        cursor, page = await self.cmd("SCAN", "0", "MATCH", "a:*", "COUNT", "100")
        self.assertEqual((cursor, page), (b"0", [b"a:1"]))

    async def test_rename(self):
        await self.cmd("SET", "a", "1", "EX", "100")
        self.assertEqual(await self.cmd("RENAME", "a", "b"), "OK")
        self.assertIsNone(await self.cmd("GET", "a"))
        self.assertEqual(await self.cmd("GET", "b"), b"1")
        self.assertIsNotNone(self.deps.store.get(b"b").expires_at)
        self.assertError(await self.cmd("RENAME", "missing", "x"), "ERR no such key")

    async def test_renamenx(self):
        await self.cmd("MSET", "a", "1", "b", "2")
        self.assertEqual(await self.cmd("RENAMENX", "a", "b"), 0)
        self.assertEqual(await self.cmd("RENAMENX", "a", "c"), 1)

    async def test_dbsize_randomkey_and_flush(self):
        self.assertIsNone(await self.cmd("RANDOMKEY"))
        await self.cmd("MSET", "a", "1", "b", "2")
        self.assertEqual(await self.cmd("DBSIZE"), 2)
        self.assertIn(await self.cmd("RANDOMKEY"), (b"a", b"b"))
        self.assertEqual(await self.cmd("FLUSHALL"), "OK")
        self.assertEqual(await self.cmd("DBSIZE"), 0)

    async def test_copy(self):
        await self.cmd("SET", "a", "1")
        await self.cmd("SET", "b", "2")
        self.assertEqual(await self.cmd("COPY", "a", "b"), 0)
        self.assertEqual(await self.cmd("COPY", "a", "b", "REPLACE"), 1)
        self.assertEqual(await self.cmd("GET", "b"), b"1")
        self.assertEqual(await self.cmd("COPY", "missing", "c"), 0)

    async def test_touch_and_unlink(self):
        await self.cmd("MSET", "a", "1", "b", "2")
        self.assertEqual(await self.cmd("TOUCH", "a", "b", "c"), 2)
        self.assertEqual(await self.cmd("UNLINK", "a", "b", "c"), 2)
