from app.client import ClientMode
from tests.helpers import CommandTestCase


class TransactionTests(CommandTestCase):
    async def test_exec_and_discard_require_multi(self):
        self.assertError(await self.cmd("EXEC"), "ERR EXEC without MULTI")
        self.assertError(await self.cmd("DISCARD"), "ERR DISCARD without MULTI")

    async def test_commands_are_queued_until_exec(self):
        self.assertEqual(await self.cmd("MULTI"), "OK")
        self.assertIs(self.client.mode, ClientMode.MULTI)
        self.assertEqual(await self.cmd("SET", "k", "1"), "QUEUED")
        self.assertEqual(await self.cmd("INCR", "k"), "QUEUED")
        self.assertIsNone(self.deps.store.get(b"k"))
        self.assertEqual(await self.cmd("EXEC"), ["OK", 2])
        self.assertIs(self.client.mode, ClientMode.NORMAL)
        self.assertEqual(await self.cmd("GET", "k"), b"2")

    async def test_empty_transaction(self):
        await self.cmd("MULTI")
        self.assertEqual(await self.cmd("EXEC"), [])

    async def test_multi_cannot_be_nested(self):
        await self.cmd("MULTI")
        self.assertError(await self.cmd("MULTI"), "ERR MULTI calls can not be nested")
        self.assertIs(self.client.mode, ClientMode.MULTI)

    async def test_discard_drops_the_queue(self):
        await self.cmd("MULTI")
        await self.cmd("SET", "k", "1")
        self.assertEqual(await self.cmd("DISCARD"), "OK")
        self.assertIsNone(await self.cmd("GET", "k"))
        self.assertError(await self.cmd("EXEC"), "ERR EXEC without MULTI")

    async def test_runtime_errors_do_not_abort_the_transaction(self):
        await self.cmd("SET", "text", "abc")
        await self.cmd("MULTI")
        await self.cmd("INCR", "text")
        await self.cmd("SET", "k", "1")
        reply = await self.cmd("EXEC")
        self.assertError(reply[0], "ERR value is not an integer")
        self.assertEqual(reply[1], "OK")
        self.assertEqual(await self.cmd("GET", "k"), b"1")

    async def test_queueing_errors_abort_the_transaction(self):
        await self.cmd("MULTI")
        await self.cmd("SET", "k", "1")
        self.assertError(await self.cmd("NOPE"), "ERR unknown command")
        self.assertError(await self.cmd("EXEC"), "EXECABORT")
        self.assertIsNone(await self.cmd("GET", "k"))
        self.assertIs(self.client.mode, ClientMode.NORMAL)

    async def test_wrong_arity_aborts_the_transaction(self):
        await self.cmd("MULTI")
        self.assertError(await self.cmd("GET"), "ERR wrong number of arguments")
        self.assertError(await self.cmd("EXEC"), "EXECABORT")

    async def test_watch_aborts_when_key_changes(self):
        other = self.new_client()
        await self.cmd("SET", "k", "1")
        self.assertEqual(await self.cmd("WATCH", "k"), "OK")
        await self.cmd("SET", "k", "2", client=other)
        await self.cmd("MULTI")
        await self.cmd("SET", "k", "3")
        self.assertIsNone(await self.cmd("EXEC"))
        self.assertEqual(await self.cmd("GET", "k"), b"2")

    async def test_watch_passes_when_key_is_untouched(self):
        await self.cmd("SET", "k", "1")
        await self.cmd("WATCH", "k")
        await self.cmd("SET", "other", "x", client=self.new_client())
        await self.cmd("MULTI")
        await self.cmd("INCR", "k")
        self.assertEqual(await self.cmd("EXEC"), [2])

    async def test_watch_detects_creation_deletion_and_in_place_edits(self):
        for prepare, mutate in (
            ((), ("SET", "k", "1")),
            (("SET", "k", "1"), ("DEL", "k")),
            (("RPUSH", "k", "a"), ("RPUSH", "k", "b")),
        ):
            await self.cmd("FLUSHALL")
            if prepare:
                await self.cmd(*prepare)
            await self.cmd("WATCH", "k")
            await self.cmd(*mutate, client=self.new_client())
            await self.cmd("MULTI")
            await self.cmd("PING")
            self.assertIsNone(await self.cmd("EXEC"), mutate)

    async def test_unwatch_and_exec_clear_watches(self):
        await self.cmd("WATCH", "k")
        self.assertEqual(await self.cmd("UNWATCH"), "OK")
        await self.cmd("SET", "k", "1", client=self.new_client())
        await self.cmd("MULTI")
        await self.cmd("PING")
        self.assertEqual(await self.cmd("EXEC"), ["PONG"])
        self.assertEqual(self.client.watch, {})

    async def test_watch_inside_multi_is_rejected(self):
        await self.cmd("MULTI")
        self.assertError(await self.cmd("WATCH", "k"), "ERR WATCH inside MULTI is not allowed")

    async def test_blocking_commands_do_not_block_inside_exec(self):
        await self.cmd("MULTI")
        await self.cmd("BLPOP", "empty", "0")
        self.assertEqual(await self.cmd("EXEC"), [None])
