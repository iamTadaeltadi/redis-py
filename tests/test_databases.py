import asyncio
import unittest

from app.config import Config, ConfigError, parse
from app.server import build_deps
from tests.helpers import CommandTestCase


class DatabaseSetupTests(unittest.TestCase):
    def test_sixteen_databases_by_default(self):
        deps = build_deps()
        self.assertEqual(len(deps.stores), 16)
        self.assertEqual(len(deps.databases), 16)
        self.assertIs(deps.stores[0], deps.store)
        self.assertIs(deps.databases[0], deps.db)
        self.assertEqual(len({id(store) for store in deps.stores}), 16)

    def test_each_database_wraps_its_own_store(self):
        deps = build_deps()
        for store, database in zip(deps.stores, deps.databases):
            self.assertIs(database.store, store)

    def test_count_follows_config(self):
        self.assertEqual(len(build_deps(Config(databases=4)).stores), 4)
        self.assertEqual(parse(["--databases", "32"]).databases, 32)

    def test_rejects_bad_counts(self):
        for value in ("0", "-1", "many"):
            with self.assertRaises(ConfigError):
                parse(["--databases", value])


class SelectTests(CommandTestCase):
    async def test_keys_are_isolated_per_database(self):
        await self.cmd("SET", "k", "zero")
        self.assertEqual(await self.cmd("SELECT", "1"), "OK")
        self.assertIsNone(await self.cmd("GET", "k"))
        await self.cmd("SET", "k", "one")
        self.assertEqual(await self.cmd("DBSIZE"), 1)
        self.assertEqual(await self.cmd("KEYS", "*"), [b"k"])
        await self.cmd("SELECT", "0")
        self.assertEqual(await self.cmd("GET", "k"), b"zero")

    async def test_selection_belongs_to_the_connection(self):
        other = self.new_client()
        await self.cmd("SELECT", "5")
        await self.cmd("SET", "k", "v")
        self.assertIsNone(await self.cmd("GET", "k", client=other))
        await self.cmd("SELECT", "5", client=other)
        self.assertEqual(await self.cmd("GET", "k", client=other), b"v")

    async def test_rejects_bad_indexes(self):
        self.assertError(await self.cmd("SELECT", "16"), "ERR DB index is out of range")
        self.assertError(await self.cmd("SELECT", "-1"), "ERR DB index is out of range")
        self.assertError(await self.cmd("SELECT", "abc"), "ERR invalid DB index")
        self.assertEqual(self.client.db, 0)

    async def test_client_info_reports_the_database(self):
        await self.cmd("SELECT", "3")
        self.assertIn(b" db=3", await self.cmd("CLIENT", "INFO"))

    async def test_flushdb_only_clears_the_selected_database(self):
        await self.cmd("SET", "k", "zero")
        await self.cmd("SELECT", "1")
        await self.cmd("SET", "k", "one")
        await self.cmd("FLUSHDB")
        self.assertEqual(await self.cmd("DBSIZE"), 0)
        await self.cmd("SELECT", "0")
        self.assertEqual(await self.cmd("GET", "k"), b"zero")

    async def test_select_inside_a_transaction(self):
        await self.cmd("MULTI")
        await self.cmd("SELECT", "2")
        await self.cmd("SET", "k", "two")
        self.assertEqual(await self.cmd("EXEC"), ["OK", "OK"])
        self.assertEqual(self.client.db, 2)
        self.assertEqual(self.deps.stores[2].get(b"k").value, b"two")
        self.assertIsNone(self.deps.store.get(b"k"))

    async def test_watch_is_scoped_to_the_database(self):
        other = self.new_client()
        await self.cmd("WATCH", "k")
        await self.cmd("SELECT", "1", client=other)
        await self.cmd("SET", "k", "elsewhere", client=other)
        await self.cmd("MULTI")
        await self.cmd("PING")
        self.assertEqual(await self.cmd("EXEC"), ["PONG"])
        await self.cmd("WATCH", "k")
        await self.cmd("SELECT", "0", client=other)
        await self.cmd("SET", "k", "here", client=other)
        await self.cmd("MULTI")
        await self.cmd("PING")
        self.assertIsNone(await self.cmd("EXEC"))

    async def test_blocked_clients_wake_only_for_their_database(self):
        other = self.new_client()
        waiting = asyncio.create_task(self.cmd("BLPOP", "queue", "0"))
        await asyncio.sleep(0.01)
        await self.cmd("SELECT", "1", client=other)
        await self.cmd("RPUSH", "queue", "wrong", client=other)
        await asyncio.sleep(0.01)
        self.assertFalse(waiting.done())
        await self.cmd("SELECT", "0", client=other)
        await self.cmd("RPUSH", "queue", "right", client=other)
        self.assertEqual(await asyncio.wait_for(waiting, 1), [b"queue", b"right"])


class KeyspaceTests(CommandTestCase):
    async def fill(self, *indexes):
        for index in indexes:
            await self.cmd("SELECT", index)
            await self.cmd("SET", "k", index)
        await self.cmd("SELECT", "0")

    async def test_flushall_clears_every_database(self):
        await self.fill(0, 1, 7)
        await self.cmd("SELECT", "1")
        self.assertEqual(await self.cmd("FLUSHALL"), "OK")
        self.assertEqual([len(store) for store in self.deps.stores], [0] * 16)

    async def test_info_lists_each_database_in_use(self):
        await self.fill(0, 3)
        await self.cmd("SELECT", "3")
        await self.cmd("SET", "temp", "v", "EX", "100")
        text = (await self.cmd("INFO", "keyspace")).decode()
        self.assertIn("db0:keys=1,expires=0", text)
        self.assertIn("db3:keys=2,expires=1", text)
        self.assertNotIn("db1:", text)

    async def test_config_reports_the_database_count(self):
        self.assertEqual(await self.cmd("CONFIG", "GET", "databases"), [b"databases", b"16"])


class MoveTests(CommandTestCase):
    async def test_move_transfers_value_and_expiry(self):
        await self.cmd("SET", "k", "v", "EX", "100")
        deadline = self.deps.store.get(b"k").expires_at
        self.assertEqual(await self.cmd("MOVE", "k", "2"), 1)
        self.assertIsNone(await self.cmd("GET", "k"))
        moved = self.deps.stores[2].get(b"k")
        self.assertEqual((moved.value, moved.expires_at), (b"v", deadline))

    async def test_move_refuses_missing_or_existing_keys(self):
        self.assertEqual(await self.cmd("MOVE", "ghost", "1"), 0)
        await self.cmd("SET", "k", "zero")
        await self.cmd("SELECT", "1")
        await self.cmd("SET", "k", "one")
        self.assertEqual(await self.cmd("MOVE", "k", "0"), 0)
        self.assertEqual(await self.cmd("GET", "k"), b"one")

    async def test_move_validates_the_target(self):
        await self.cmd("SET", "k", "v")
        self.assertError(await self.cmd("MOVE", "k", "0"), "ERR source and destination objects")
        self.assertError(await self.cmd("MOVE", "k", "99"), "ERR DB index is out of range")
        self.assertError(await self.cmd("MOVE", "k", "x"), "ERR invalid DB index")

    async def test_move_wakes_clients_blocked_on_the_target(self):
        other = self.new_client()
        await self.cmd("SELECT", "1", client=other)
        waiting = asyncio.create_task(self.cmd("BLPOP", "queue", "0", client=other))
        await asyncio.sleep(0.01)
        await self.cmd("RPUSH", "queue", "job")
        await asyncio.sleep(0.01)
        self.assertFalse(waiting.done())
        await self.cmd("MOVE", "queue", "1")
        self.assertEqual(await asyncio.wait_for(waiting, 1), [b"queue", b"job"])


class CopyAcrossDatabasesTests(CommandTestCase):
    async def test_copy_to_another_database(self):
        await self.cmd("RPUSH", "list", "a", "b")
        self.assertEqual(await self.cmd("COPY", "list", "list", "DB", "1"), 1)
        await self.cmd("RPUSH", "list", "c")
        await self.cmd("SELECT", "1")
        self.assertEqual(await self.cmd("LRANGE", "list", "0", "-1"), [b"a", b"b"])

    async def test_copy_respects_replace_in_the_target(self):
        await self.cmd("SET", "k", "new")
        await self.cmd("SELECT", "1")
        await self.cmd("SET", "k", "old")
        await self.cmd("SELECT", "0")
        self.assertEqual(await self.cmd("COPY", "k", "k", "DB", "1"), 0)
        self.assertEqual(await self.cmd("COPY", "k", "k", "REPLACE", "DB", "1"), 1)
        self.assertEqual(self.deps.stores[1].get(b"k").value, b"new")

    async def test_copy_rejects_bad_arguments(self):
        await self.cmd("SET", "k", "v")
        self.assertError(await self.cmd("COPY", "k", "k"), "ERR source and destination objects")
        self.assertError(await self.cmd("COPY", "k", "k", "DB", "0"), "ERR source and destination")
        self.assertError(await self.cmd("COPY", "k", "j", "DB"), "ERR syntax error")
        self.assertError(await self.cmd("COPY", "k", "j", "DB", "50"), "ERR DB index is out of range")


class SwapTests(CommandTestCase):
    async def test_swapdb_exchanges_contents(self):
        await self.cmd("SET", "a", "zero")
        await self.cmd("SELECT", "1")
        await self.cmd("SET", "b", "one")
        self.assertEqual(await self.cmd("SWAPDB", "0", "1"), "OK")
        self.assertEqual(await self.cmd("KEYS", "*"), [b"a"])
        await self.cmd("SELECT", "0")
        self.assertEqual(await self.cmd("KEYS", "*"), [b"b"])

    async def test_swapdb_with_itself_is_a_no_op(self):
        await self.cmd("SET", "a", "v")
        self.assertEqual(await self.cmd("SWAPDB", "0", "0"), "OK")
        self.assertEqual(await self.cmd("GET", "a"), b"v")

    async def test_swapdb_validates_indexes(self):
        self.assertError(await self.cmd("SWAPDB", "x", "1"), "ERR invalid first DB index")
        self.assertError(await self.cmd("SWAPDB", "0", "y"), "ERR invalid second DB index")
        self.assertError(await self.cmd("SWAPDB", "0", "16"), "ERR DB index is out of range")

    async def test_swapdb_invalidates_watched_keys(self):
        await self.cmd("SET", "k", "v")
        await self.cmd("WATCH", "k")
        await self.cmd("SWAPDB", "0", "1", client=self.new_client())
        await self.cmd("MULTI")
        await self.cmd("PING")
        self.assertIsNone(await self.cmd("EXEC"))

    async def test_swapdb_wakes_clients_blocked_on_swapped_in_keys(self):
        other = self.new_client()
        await self.cmd("SELECT", "1", client=other)
        await self.cmd("RPUSH", "queue", "job", client=other)
        waiting = asyncio.create_task(self.cmd("BLPOP", "queue", "0"))
        await asyncio.sleep(0.01)
        self.assertFalse(waiting.done())
        await self.cmd("SWAPDB", "0", "1", client=other)
        self.assertEqual(await asyncio.wait_for(waiting, 1), [b"queue", b"job"])
