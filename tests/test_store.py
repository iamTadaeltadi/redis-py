import asyncio
import unittest

from app.store import Store, type_name
from app.util import now_ms


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.store = Store()

    def test_set_and_get(self):
        self.store.set(b"k", b"v")
        self.assertEqual(self.store.get(b"k").value, b"v")
        self.assertIsNone(self.store.get(b"missing"))

    def test_delete(self):
        self.store.set(b"k", b"v")
        self.assertTrue(self.store.delete(b"k"))
        self.assertFalse(self.store.delete(b"k"))
        self.assertEqual(len(self.store), 0)

    def test_expired_keys_disappear_on_access(self):
        self.store.set(b"old", b"v", now_ms() - 1)
        self.store.set(b"new", b"v", now_ms() + 60000)
        self.assertIsNone(self.store.get(b"old"))
        self.assertIsNotNone(self.store.get(b"new"))
        self.assertEqual(self.store.keys(), [b"new"])

    def test_update_keeps_expiry(self):
        deadline = now_ms() + 60000
        self.store.set(b"k", b"1", deadline)
        self.store.update(b"k", b"2")
        entry = self.store.get(b"k")
        self.assertEqual((entry.value, entry.expires_at), (b"2", deadline))

    def test_set_clears_expiry(self):
        self.store.set(b"k", b"1", now_ms() + 60000)
        self.store.set(b"k", b"2")
        self.assertIsNone(self.store.get(b"k").expires_at)

    def test_clear(self):
        self.store.set(b"a", b"1")
        self.store.set(b"b", b"2")
        self.store.clear()
        self.assertEqual(self.store.keys(), [])

    def test_type_name(self):
        self.assertEqual(type_name(b"text"), "string")

    def test_versions_change_only_for_watched_keys(self):
        self.store.set(b"k", b"1")
        self.assertEqual(self.store.version(b"k"), 0)
        watched = self.store.watch(b"k")
        self.store.set(b"k", b"2")
        self.assertNotEqual(self.store.version(b"k"), watched)

    def test_delete_bumps_watched_version(self):
        self.store.set(b"k", b"1")
        watched = self.store.watch(b"k")
        self.store.delete(b"k")
        self.assertNotEqual(self.store.version(b"k"), watched)

    def test_unwatch_forgets_versions(self):
        self.store.watch(b"k")
        self.store.watch(b"k")
        self.store.set(b"k", b"1")
        self.store.unwatch(b"k")
        self.assertNotEqual(self.store.version(b"k"), 0)
        self.store.unwatch(b"k")
        self.assertEqual(self.store.version(b"k"), 0)

    def test_expire_cycle_removes_expired_keys(self):
        for index in range(50):
            self.store.set(b"dead:%d" % index, b"v", now_ms() - 1)
        self.store.set(b"alive", b"v", now_ms() + 60000)
        removed = 0
        for _ in range(5):
            removed += self.store.expire_cycle(limit=20)
        self.assertEqual(removed, 50)
        self.assertEqual(len(self.store), 1)


class WaiterTests(unittest.IsolatedAsyncioTestCase):
    async def test_wait_times_out(self):
        store = Store()
        self.assertFalse(await store.wait([b"k"], 0.01))

    async def test_notify_wakes_a_waiter(self):
        store = Store()
        task = asyncio.create_task(store.wait([b"k"], 1))
        await asyncio.sleep(0)
        store.notify(b"k", 1)
        self.assertTrue(await task)

    async def test_notify_count_limits_wakeups(self):
        store = Store()
        first = asyncio.create_task(store.wait([b"k"], 0.05))
        second = asyncio.create_task(store.wait([b"k"], 0.05))
        await asyncio.sleep(0)
        store.notify(b"k", 1)
        self.assertEqual([await first, await second], [True, False])

    async def test_waiters_are_removed_after_waking(self):
        store = Store()
        await store.wait([b"a", b"b"], 0.01)
        store.notify(b"a")
        store.notify(b"b")
        self.assertFalse(await store.wait([b"a"], 0.01))
