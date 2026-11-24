import asyncio
import unittest

from app.store import Stream
from app.util import now_ms
from tests.helpers import CommandTestCase, decode_all


def filled(count=5):
    stream = Stream()
    for sequence in range(1, count + 1):
        stream.add(b"%d-0" % sequence, [b"n", b"%d" % sequence])
    return stream


class GroupModelTests(unittest.TestCase):
    def test_stream_counts_entries_ever_added(self):
        stream = filled(3)
        stream.delete([(2, 0)])
        stream.trim(1)
        self.assertEqual((len(stream), stream.entries_added), (1, 3))
        self.assertEqual(stream.max_deleted_id, (2, 0))
        self.assertEqual(stream.first_id, (3, 0))
        self.assertEqual(Stream().first_id, (0, 0))

    def test_get_and_count_after(self):
        stream = filled(4)
        self.assertEqual(stream.get((2, 0)), [b"n", b"2"])
        self.assertIsNone(stream.get((2, 1)))
        self.assertEqual(stream.count_after((0, 0)), 4)
        self.assertEqual(stream.count_after((2, 0)), 2)
        self.assertEqual(stream.count_after(stream.last_id), 0)

    def test_new_group_estimates_entries_read(self):
        stream = filled(5)
        self.assertEqual(stream.create_group(b"tail", stream.last_id).entries_read, 5)
        self.assertEqual(stream.create_group(b"head", (0, 0)).entries_read, 0)
        self.assertEqual(stream.create_group(b"mid", (3, 0)).entries_read, 3)
        self.assertEqual(stream.create_group(b"given", (3, 0), 9).entries_read, 9)
        self.assertEqual(sorted(stream.groups), [b"given", b"head", b"mid", b"tail"])

    def test_delivery_tracks_owner_time_and_count(self):
        group = filled().create_group(b"g", (0, 0))
        alice, created = group.ensure_consumer(b"alice", 100)
        self.assertTrue(created)
        self.assertEqual(group.ensure_consumer(b"alice", 999), (alice, False))
        self.assertEqual((alice.seen_at, alice.active_at), (100, -1))
        pending = group.deliver((1, 0), alice, 150)
        self.assertEqual((pending.consumer, pending.delivered_at, pending.deliveries), (alice, 150, 1))
        group.deliver((1, 0), alice, 175)
        self.assertEqual(pending.deliveries, 2)
        group.deliver((1, 0), alice, 180, 7)
        self.assertEqual(pending.deliveries, 7)

    def test_redelivery_moves_ownership(self):
        group = filled().create_group(b"g", (0, 0))
        alice, _ = group.ensure_consumer(b"alice", 1)
        bob, _ = group.ensure_consumer(b"bob", 1)
        group.deliver((1, 0), alice, 10)
        group.deliver((1, 0), bob, 20)
        self.assertEqual((alice.pending, bob.pending), (set(), {(1, 0)}))
        self.assertIs(group.pending[(1, 0)].consumer, bob)

    def test_ack_removes_from_both_lists(self):
        group = filled().create_group(b"g", (0, 0))
        alice, _ = group.ensure_consumer(b"alice", 1)
        group.deliver((1, 0), alice, 10)
        self.assertTrue(group.ack((1, 0)))
        self.assertFalse(group.ack((1, 0)))
        self.assertEqual((group.pending, alice.pending), ({}, set()))

    def test_deleting_a_consumer_drops_its_pending_entries(self):
        group = filled().create_group(b"g", (0, 0))
        alice, _ = group.ensure_consumer(b"alice", 1)
        bob, _ = group.ensure_consumer(b"bob", 1)
        group.deliver((1, 0), alice, 10)
        group.deliver((2, 0), alice, 10)
        group.deliver((3, 0), bob, 10)
        self.assertEqual(group.delete_consumer(b"alice"), 2)
        self.assertEqual(group.delete_consumer(b"alice"), 0)
        self.assertEqual(list(group.pending), [(3, 0)])

    def test_pending_ids_are_sorted_and_filtered(self):
        group = filled().create_group(b"g", (0, 0))
        alice, _ = group.ensure_consumer(b"alice", 1)
        bob, _ = group.ensure_consumer(b"bob", 1)
        for entry_id, owner in (((3, 0), alice), ((1, 0), bob), ((2, 0), alice)):
            group.deliver(entry_id, owner, 10)
        self.assertEqual(group.pending_ids(), [(1, 0), (2, 0), (3, 0)])
        self.assertEqual(group.pending_ids((2, 0), (2, 5)), [(2, 0)])
        self.assertEqual(group.pending_ids(consumer=alice), [(2, 0), (3, 0)])

    def test_clone_is_independent(self):
        stream = filled()
        group = stream.create_group(b"g", (2, 0))
        alice, _ = group.ensure_consumer(b"alice", 1)
        group.deliver((1, 0), alice, 10)
        copy = stream.clone()
        group.ack((1, 0))
        stream.groups.clear()
        twin = copy.groups[b"g"]
        self.assertEqual((twin.last_id, twin.entries_read), ((2, 0), 2))
        self.assertEqual(twin.pending_ids(), [(1, 0)])
        self.assertIs(twin.pending[(1, 0)].consumer, twin.consumers[b"alice"])
        self.assertEqual(twin.consumers[b"alice"].pending, {(1, 0)})


class RecordingLog:
    def __init__(self):
        self.writes = []

    def write(self, data):
        self.writes.append(data)


class GroupCommandTestCase(CommandTestCase):
    def setUp(self):
        super().setUp()
        self.log = RecordingLog()
        self.deps.aof = self.log

    def logged(self):
        commands = decode_all(b"".join(self.log.writes))
        self.log.writes.clear()
        return commands

    async def fill(self, key="s", count=3):
        for sequence in range(1, count + 1):
            await self.cmd("XADD", key, "%d-0" % sequence, "n", sequence)
        self.log.writes.clear()

    def group(self, name=b"g", key=b"s"):
        return self.deps.store.get(key).value.groups[name]


class XGroupTests(GroupCommandTestCase):
    async def test_create_needs_the_stream_unless_mkstream(self):
        self.assertError(await self.cmd("XGROUP", "CREATE", "s", "g", "$"), "ERR The XGROUP subcommand")
        self.assertEqual(await self.cmd("XGROUP", "CREATE", "s", "g", "$", "MKSTREAM"), "OK")
        self.assertEqual(await self.cmd("TYPE", "s"), "stream")
        self.assertEqual(await self.cmd("XLEN", "s"), 0)
        self.assertEqual(self.group().last_id, (0, 0))

    async def test_create_positions_the_group(self):
        await self.fill()
        await self.cmd("XGROUP", "CREATE", "s", "tail", "$")
        await self.cmd("XGROUP", "CREATE", "s", "head", "0")
        await self.cmd("XGROUP", "CREATE", "s", "mid", "2-0", "ENTRIESREAD", "7")
        self.assertEqual((self.group(b"tail").last_id, self.group(b"tail").entries_read), ((3, 0), 3))
        self.assertEqual((self.group(b"head").last_id, self.group(b"head").entries_read), ((0, 0), 0))
        self.assertEqual((self.group(b"mid").last_id, self.group(b"mid").entries_read), ((2, 0), 7))

    async def test_create_rejects_duplicates_and_bad_input(self):
        await self.fill()
        await self.cmd("XGROUP", "CREATE", "s", "g", "$")
        self.assertError(await self.cmd("XGROUP", "CREATE", "s", "g", "0"), "BUSYGROUP")
        self.assertError(await self.cmd("XGROUP", "CREATE", "s", "h", "nope"), "ERR Invalid stream ID")
        self.assertError(await self.cmd("XGROUP", "CREATE", "s", "h", "0", "BOGUS"), "ERR syntax error")
        self.assertError(
            await self.cmd("XGROUP", "CREATE", "s", "h", "0", "ENTRIESREAD", "-5"), "ERR value for ENTRIESREAD"
        )
        self.assertError(await self.cmd("XGROUP", "CREATE", "s"), "ERR wrong number of arguments")
        await self.cmd("SET", "text", "v")
        self.assertError(await self.cmd("XGROUP", "CREATE", "text", "g", "$"), "WRONGTYPE")

    async def test_create_is_logged_with_a_concrete_position(self):
        await self.fill()
        await self.cmd("XGROUP", "CREATE", "s", "g", "$")
        await self.cmd("XGROUP", "CREATE", "new", "g", "$", "MKSTREAM")
        self.assertEqual(
            self.logged(),
            [
                [b"XGROUP", b"CREATE", b"s", b"g", b"3-0", b"ENTRIESREAD", b"3"],
                [b"XGROUP", b"CREATE", b"new", b"g", b"0-0", b"MKSTREAM", b"ENTRIESREAD", b"0"],
            ],
        )

    async def test_setid_moves_the_group(self):
        await self.fill()
        await self.cmd("XGROUP", "CREATE", "s", "g", "$")
        self.assertEqual(await self.cmd("XGROUP", "SETID", "s", "g", "1-0"), "OK")
        self.assertEqual((self.group().last_id, self.group().entries_read), ((1, 0), 1))
        await self.cmd("XGROUP", "SETID", "s", "g", "$", "ENTRIESREAD", "10")
        self.assertEqual((self.group().last_id, self.group().entries_read), ((3, 0), 10))
        self.assertError(await self.cmd("XGROUP", "SETID", "s", "ghost", "$"), "NOGROUP")
        self.assertError(await self.cmd("XGROUP", "SETID", "s", "g", "$", "MKSTREAM"), "ERR syntax error")

    async def test_destroy(self):
        await self.fill()
        await self.cmd("XGROUP", "CREATE", "s", "g", "$")
        self.logged()
        self.assertEqual(await self.cmd("XGROUP", "DESTROY", "s", "g"), 1)
        self.assertEqual(await self.cmd("XGROUP", "DESTROY", "s", "g"), 0)
        self.assertEqual(await self.cmd("XGROUP", "DESTROY", "missing", "g"), 0)
        self.assertEqual(self.logged(), [[b"XGROUP", b"DESTROY", b"s", b"g"]])

    async def test_consumers_can_be_created_and_deleted(self):
        await self.fill()
        await self.cmd("XGROUP", "CREATE", "s", "g", "$")
        self.logged()
        self.assertEqual(await self.cmd("XGROUP", "CREATECONSUMER", "s", "g", "alice"), 1)
        self.assertEqual(await self.cmd("XGROUP", "CREATECONSUMER", "s", "g", "alice"), 0)
        self.assertEqual(list(self.group().consumers), [b"alice"])
        self.assertEqual(await self.cmd("XGROUP", "DELCONSUMER", "s", "g", "alice"), 0)
        self.assertEqual(self.group().consumers, {})
        self.assertError(await self.cmd("XGROUP", "CREATECONSUMER", "s", "ghost", "a"), "NOGROUP")
        self.assertError(await self.cmd("XGROUP", "DELCONSUMER", "nokey", "g", "a"), "NOGROUP")
        self.assertEqual(
            self.logged(),
            [
                [b"XGROUP", b"CREATECONSUMER", b"s", b"g", b"alice"],
                [b"XGROUP", b"DELCONSUMER", b"s", b"g", b"alice"],
            ],
        )

    async def test_unknown_subcommand(self):
        self.assertError(await self.cmd("XGROUP", "BOGUS", "s"), "ERR unknown subcommand 'BOGUS'")
        self.assertError(await self.cmd("XGROUP", "DESTROY", "s"), "ERR wrong number of arguments")

    async def test_groups_survive_copy(self):
        await self.fill()
        await self.cmd("XGROUP", "CREATE", "s", "g", "1-0")
        await self.cmd("COPY", "s", "twin")
        await self.cmd("XGROUP", "DESTROY", "s", "g")
        self.assertEqual(self.group(key=b"twin").last_id, (1, 0))


class XClaimTests(GroupCommandTestCase):
    async def asyncSetUp(self):
        await self.fill()
        await self.cmd("XGROUP", "CREATE", "s", "g", "0")
        self.logged()

    def pending(self, entry_id):
        entry = self.group().pending[entry_id]
        return entry.consumer.name, entry.deliveries

    async def test_only_pending_entries_are_claimed_without_force(self):
        self.assertEqual(await self.cmd("XCLAIM", "s", "g", "alice", "0", "1-0"), [])
        self.assertEqual(self.group().pending, {})
        self.assertEqual(
            await self.cmd("XCLAIM", "s", "g", "alice", "0", "1-0", "2-0", "FORCE"),
            [[b"1-0", [b"n", b"1"]], [b"2-0", [b"n", b"2"]]],
        )
        self.assertEqual(self.group().pending_ids(), [(1, 0), (2, 0)])
        self.assertEqual(self.group().consumers[b"alice"].pending, {(1, 0), (2, 0)})

    async def test_claim_moves_ownership_and_counts_deliveries(self):
        await self.cmd("XCLAIM", "s", "g", "alice", "0", "1-0", "FORCE", "JUSTID")
        self.assertEqual(self.pending((1, 0)), (b"alice", 1))
        self.assertEqual(await self.cmd("XCLAIM", "s", "g", "bob", "0", "1-0"), [[b"1-0", [b"n", b"1"]]])
        self.assertEqual(self.pending((1, 0)), (b"bob", 2))
        self.assertEqual(await self.cmd("XCLAIM", "s", "g", "bob", "0", "1-0", "JUSTID"), [b"1-0"])
        self.assertEqual(self.pending((1, 0)), (b"bob", 2))
        await self.cmd("XCLAIM", "s", "g", "bob", "0", "1-0", "RETRYCOUNT", "9")
        self.assertEqual(self.pending((1, 0)), (b"bob", 9))
        self.assertEqual(self.group().consumers[b"alice"].pending, set())

    async def test_min_idle_time_filters_recent_deliveries(self):
        await self.cmd("XCLAIM", "s", "g", "alice", "0", "1-0", "FORCE", "JUSTID")
        self.assertEqual(await self.cmd("XCLAIM", "s", "g", "bob", "60000", "1-0", "JUSTID"), [])
        await self.cmd("XCLAIM", "s", "g", "alice", "0", "1-0", "JUSTID", "IDLE", "120000")
        self.assertEqual(await self.cmd("XCLAIM", "s", "g", "bob", "60000", "1-0", "JUSTID"), [b"1-0"])

    async def test_time_and_idle_set_the_delivery_time(self):
        await self.cmd("XCLAIM", "s", "g", "alice", "0", "1-0", "FORCE", "JUSTID", "TIME", "5000")
        self.assertEqual(self.group().pending[(1, 0)].delivered_at, 5000)
        await self.cmd("XCLAIM", "s", "g", "alice", "0", "1-0", "JUSTID", "TIME", "99999999999999")
        self.assertLessEqual(self.group().pending[(1, 0)].delivered_at, now_ms())

    async def test_deleted_entries_leave_the_pending_list(self):
        await self.cmd("XCLAIM", "s", "g", "alice", "0", "1-0", "2-0", "FORCE", "JUSTID")
        await self.cmd("XDEL", "s", "1-0")
        self.assertEqual(await self.cmd("XCLAIM", "s", "g", "bob", "0", "1-0", "2-0", "JUSTID"), [b"2-0"])
        self.assertEqual(self.group().pending_ids(), [(2, 0)])
        self.assertEqual(await self.cmd("XCLAIM", "s", "g", "bob", "0", "9-0", "FORCE"), [])

    async def test_lastid_only_moves_the_group_forward(self):
        await self.cmd("XCLAIM", "s", "g", "alice", "0", "1-0", "FORCE", "JUSTID", "LASTID", "2-0")
        self.assertEqual(self.group().last_id, (2, 0))
        await self.cmd("XCLAIM", "s", "g", "alice", "0", "1-0", "JUSTID", "LASTID", "1-0")
        self.assertEqual(self.group().last_id, (2, 0))

    async def test_claims_are_logged_in_absolute_form(self):
        await self.cmd("XCLAIM", "s", "g", "alice", "0", "1-0", "FORCE", "TIME", "5000")
        self.assertEqual(
            self.logged(),
            [
                [b"XGROUP", b"CREATECONSUMER", b"s", b"g", b"alice"],
                [b"XCLAIM", b"s", b"g", b"alice", b"0", b"1-0", b"TIME", b"5000"]
                + [b"RETRYCOUNT", b"2", b"FORCE", b"JUSTID", b"LASTID", b"0-0"],
            ],
        )
        await self.cmd("XCLAIM", "s", "g", "alice", "0", "2-0")
        self.assertEqual(self.logged(), [])

    async def test_replaying_the_log_rebuilds_the_pending_list(self):
        await self.cmd("XCLAIM", "s", "g", "alice", "0", "1-0", "3-0", "FORCE", "LASTID", "3-0")
        await self.cmd("XCLAIM", "s", "g", "bob", "0", "3-0", "RETRYCOUNT", "5")
        commands = self.logged()
        await self.cmd("XGROUP", "DESTROY", "s", "g")
        await self.cmd("XGROUP", "CREATE", "s", "g", "0")
        original = {(1, 0): (b"alice", 2), (3, 0): (b"bob", 5)}
        for command in commands:
            await self.cmd(*command)
        self.assertEqual({entry_id: self.pending(entry_id) for entry_id in self.group().pending}, original)
        self.assertEqual(self.group().last_id, (3, 0))

    async def test_argument_errors(self):
        self.assertError(await self.cmd("XCLAIM", "s", "ghost", "a", "0", "1-0"), "NOGROUP No such key")
        self.assertError(await self.cmd("XCLAIM", "nokey", "g", "a", "0", "1-0"), "NOGROUP No such key")
        self.assertError(await self.cmd("XCLAIM", "s", "g", "a", "x", "1-0"), "ERR Invalid min-idle-time")
        self.assertError(await self.cmd("XCLAIM", "s", "g", "a", "0", "FORCE"), "ERR Invalid stream ID")
        self.assertError(await self.cmd("XCLAIM", "s", "g", "a", "0", "1-0", "IDLE"), "ERR syntax error")
        self.assertError(await self.cmd("XCLAIM", "s", "g", "a", "0", "1-0", "IDLE", "-1"), "ERR Invalid IDLE")
        self.assertError(await self.cmd("XCLAIM", "s", "g", "a", "0", "1-0", "BOGUS", "1"), "ERR syntax error")


class XReadGroupTests(GroupCommandTestCase):
    async def asyncSetUp(self):
        await self.fill()
        await self.cmd("XGROUP", "CREATE", "s", "g", "0")
        self.logged()

    async def read(self, consumer, *options, start=">", client=None):
        return await self.cmd(
            "XREADGROUP", "GROUP", "g", consumer, *options, "STREAMS", "s", start, client=client
        )

    async def test_new_entries_are_delivered_once(self):
        self.assertEqual(
            await self.read("alice", "COUNT", "2"),
            [[b"s", [[b"1-0", [b"n", b"1"]], [b"2-0", [b"n", b"2"]]]]],
        )
        self.assertEqual(await self.read("bob"), [[b"s", [[b"3-0", [b"n", b"3"]]]]])
        self.assertIsNone(await self.read("alice"))
        group = self.group()
        self.assertEqual((group.last_id, group.entries_read), ((3, 0), 3))
        self.assertEqual(group.consumers[b"alice"].pending, {(1, 0), (2, 0)})
        self.assertEqual(group.consumers[b"bob"].pending, {(3, 0)})
        self.assertEqual(group.pending[(1, 0)].deliveries, 1)

    async def test_history_returns_the_consumers_own_pending_entries(self):
        await self.read("alice", "COUNT", "2")
        await self.read("bob")
        self.assertEqual(
            await self.read("alice", start="0"),
            [[b"s", [[b"1-0", [b"n", b"1"]], [b"2-0", [b"n", b"2"]]]]],
        )
        self.assertEqual(await self.read("alice", start="1-0"), [[b"s", [[b"2-0", [b"n", b"2"]]]]])
        self.assertEqual(await self.read("alice", "COUNT", "1", start="0"), [[b"s", [[b"1-0", [b"n", b"1"]]]]])
        self.assertEqual(await self.read("carol", start="0"), [[b"s", []]])
        self.assertEqual(self.group().pending[(1, 0)].deliveries, 3)
        self.assertEqual(self.group().pending[(3, 0)].deliveries, 1)

    async def test_history_shows_deleted_entries_without_fields(self):
        await self.read("alice")
        await self.cmd("XDEL", "s", "2-0")
        reply = await self.read("alice", start="0")
        self.assertEqual(reply[0][1][1], [b"2-0", None])

    async def test_noack_skips_the_pending_list(self):
        self.assertEqual(len((await self.read("alice", "NOACK"))[0][1]), 3)
        self.assertEqual(self.group().pending, {})
        self.assertEqual(self.group().last_id, (3, 0))

    async def test_group_created_at_the_tail_only_sees_later_entries(self):
        await self.cmd("XGROUP", "CREATE", "s", "late", "$")
        read = ("XREADGROUP", "GROUP", "late", "c", "STREAMS", "s", ">")
        self.assertIsNone(await self.cmd(*read))
        await self.cmd("XADD", "s", "4-0", "n", "4")
        self.assertEqual(await self.cmd(*read), [[b"s", [[b"4-0", [b"n", b"4"]]]]])

    async def test_rewound_group_reassigns_pending_entries(self):
        await self.read("alice")
        await self.cmd("XGROUP", "SETID", "s", "g", "0")
        await self.read("bob", "COUNT", "1")
        self.assertIs(self.group().pending[(1, 0)].consumer, self.group().consumers[b"bob"])
        self.assertEqual(self.group().consumers[b"alice"].pending, {(2, 0), (3, 0)})

    async def test_several_streams(self):
        await self.cmd("XADD", "t", "9-0", "x", "y")
        await self.cmd("XGROUP", "CREATE", "t", "g", "0")
        reply = await self.cmd("XREADGROUP", "GROUP", "g", "c", "COUNT", "1", "STREAMS", "s", "t", ">", ">")
        self.assertEqual(reply, [[b"s", [[b"1-0", [b"n", b"1"]]]], [b"t", [[b"9-0", [b"x", b"y"]]]]])

    async def test_block_waits_for_new_entries(self):
        await self.read("alice")
        waiting = asyncio.create_task(self.read("alice", "BLOCK", "0"))
        await asyncio.sleep(0.01)
        self.assertFalse(waiting.done())
        await self.cmd("XADD", "s", "4-0", "n", "4", client=self.new_client())
        self.assertEqual(await asyncio.wait_for(waiting, 1), [[b"s", [[b"4-0", [b"n", b"4"]]]]])
        self.assertEqual(self.group().pending[(4, 0)].consumer.name, b"alice")

    async def test_blocked_consumers_share_new_entries(self):
        await self.read("alice")
        first = self.new_client()
        second = self.new_client()
        one = asyncio.create_task(self.read("one", "BLOCK", "0", "COUNT", "1", client=first))
        two = asyncio.create_task(self.read("two", "BLOCK", "0", "COUNT", "1", client=second))
        await asyncio.sleep(0.01)
        await self.cmd("XADD", "s", "4-0", "n", "4")
        await self.cmd("XADD", "s", "5-0", "n", "5")
        replies = await asyncio.wait_for(asyncio.gather(one, two), 1)
        self.assertEqual(sorted(reply[0][1][0][0] for reply in replies), [b"4-0", b"5-0"])

    async def test_block_times_out(self):
        await self.read("alice")
        self.assertIsNone(await self.read("alice", "BLOCK", "20"))

    async def test_block_fails_when_the_group_is_destroyed(self):
        await self.read("alice")
        waiting = asyncio.create_task(self.read("alice", "BLOCK", "0"))
        await asyncio.sleep(0.01)
        await self.cmd("XGROUP", "DESTROY", "s", "g", client=self.new_client())
        self.assertError(await asyncio.wait_for(waiting, 1), "NOGROUP")

    async def test_errors(self):
        self.assertError(await self.read("alice", start="$"), "ERR The $ ID is meaningless")
        self.assertError(
            await self.cmd("XREADGROUP", "GROUP", "ghost", "c", "STREAMS", "s", ">"),
            "NOGROUP No such key 's' or consumer group 'ghost' in XREADGROUP",
        )
        self.assertError(
            await self.cmd("XREADGROUP", "GROUP", "g", "c", "STREAMS", "s", "t", ">"),
            "ERR Unbalanced 'xreadgroup' list of streams",
        )
        self.assertError(await self.cmd("XREADGROUP", "GRP", "g", "c", "STREAMS", "s", ">"), "ERR syntax error")
        self.assertError(await self.cmd("XREAD", "NOACK", "STREAMS", "s", "0"), "ERR syntax error")

    async def test_deliveries_are_logged_as_claims(self):
        await self.read("alice", "COUNT", "1")
        commands = self.logged()
        self.assertEqual(commands[0], [b"XGROUP", b"CREATECONSUMER", b"s", b"g", b"alice"])
        self.assertEqual(commands[1][:6], [b"XCLAIM", b"s", b"g", b"alice", b"0", b"1-0"])
        self.assertEqual(commands[1][8:], [b"RETRYCOUNT", b"1", b"FORCE", b"JUSTID", b"LASTID", b"1-0"])
        self.assertEqual(commands[2], [b"XGROUP", b"SETID", b"s", b"g", b"1-0", b"ENTRIESREAD", b"1"])

    async def test_replaying_the_log_rebuilds_group_state(self):
        await self.read("alice", "COUNT", "2")
        await self.read("bob", "NOACK")
        await self.read("alice", start="1-0")
        commands = self.logged()
        await self.cmd("XGROUP", "DESTROY", "s", "g")
        await self.cmd("XGROUP", "CREATE", "s", "g", "0")
        for command in commands:
            await self.cmd(*command)
        group = self.group()
        self.assertEqual((group.last_id, group.entries_read), ((3, 0), 3))
        self.assertEqual(sorted(group.consumers), [b"alice", b"bob"])
        self.assertEqual(
            {entry_id: entry.deliveries for entry_id, entry in group.pending.items()},
            {(1, 0): 1, (2, 0): 2},
        )

    async def test_nothing_is_logged_when_nothing_is_delivered(self):
        await self.read("alice")
        self.logged()
        self.assertIsNone(await self.read("alice"))
        self.assertEqual(self.logged(), [])

    async def test_does_not_block_inside_a_transaction(self):
        await self.read("alice")
        await self.cmd("MULTI")
        await self.read("alice", "BLOCK", "0")
        self.assertEqual(await self.cmd("EXEC"), [None])


class XAckTests(GroupCommandTestCase):
    async def asyncSetUp(self):
        await self.fill()
        await self.cmd("XGROUP", "CREATE", "s", "g", "0")
        await self.cmd("XREADGROUP", "GROUP", "g", "alice", "STREAMS", "s", ">")
        self.logged()

    async def test_ack_removes_pending_entries(self):
        self.assertEqual(await self.cmd("XACK", "s", "g", "1-0", "3-0", "9-9"), 2)
        self.assertEqual(self.group().pending_ids(), [(2, 0)])
        self.assertEqual(self.group().consumers[b"alice"].pending, {(2, 0)})
        self.assertEqual(await self.cmd("XACK", "s", "g", "1-0"), 0)
        self.assertEqual(
            await self.cmd("XREADGROUP", "GROUP", "g", "alice", "STREAMS", "s", "0"),
            [[b"s", [[b"2-0", [b"n", b"2"]]]]],
        )

    async def test_missing_key_or_group_acks_nothing(self):
        self.assertEqual(await self.cmd("XACK", "nokey", "g", "1-0"), 0)
        self.assertEqual(await self.cmd("XACK", "s", "ghost", "1-0"), 0)
        self.assertError(await self.cmd("XACK", "s", "g", "bad"), "ERR Invalid stream ID")
        self.assertEqual(self.group().pending_ids(), [(1, 0), (2, 0), (3, 0)])

    async def test_only_effective_acks_are_logged(self):
        await self.cmd("XACK", "s", "g", "9-9")
        self.assertEqual(self.logged(), [])
        await self.cmd("XACK", "s", "g", "1-0")
        self.assertEqual(self.logged(), [[b"XACK", b"s", b"g", b"1-0"]])


class XPendingTests(GroupCommandTestCase):
    async def asyncSetUp(self):
        await self.fill(count=4)
        await self.cmd("XGROUP", "CREATE", "s", "g", "0")
        await self.cmd("XREADGROUP", "GROUP", "g", "bob", "COUNT", "1", "STREAMS", "s", ">")
        await self.cmd("XREADGROUP", "GROUP", "g", "alice", "COUNT", "2", "STREAMS", "s", ">")

    def rows(self, reply):
        return [(row[0], row[1], row[3]) for row in reply]

    async def test_summary(self):
        self.assertEqual(
            await self.cmd("XPENDING", "s", "g"),
            [3, b"1-0", b"3-0", [[b"alice", b"2"], [b"bob", b"1"]]],
        )

    async def test_summary_of_an_idle_group(self):
        await self.cmd("XGROUP", "CREATE", "s", "quiet", "$")
        self.assertEqual(await self.cmd("XPENDING", "s", "quiet"), [0, None, None, None])

    async def test_extended_form_lists_entries(self):
        reply = await self.cmd("XPENDING", "s", "g", "-", "+", "10")
        self.assertEqual(
            self.rows(reply), [(b"1-0", b"bob", 1), (b"2-0", b"alice", 1), (b"3-0", b"alice", 1)]
        )
        self.assertTrue(all(0 <= row[2] < 5000 for row in reply))

    async def test_range_count_and_consumer_filters(self):
        self.assertEqual(self.rows(await self.cmd("XPENDING", "s", "g", "-", "+", "2")), [
            (b"1-0", b"bob", 1), (b"2-0", b"alice", 1),
        ])
        self.assertEqual(self.rows(await self.cmd("XPENDING", "s", "g", "(1-0", "2", "10")), [
            (b"2-0", b"alice", 1),
        ])
        self.assertEqual(self.rows(await self.cmd("XPENDING", "s", "g", "-", "+", "10", "bob")), [
            (b"1-0", b"bob", 1),
        ])
        self.assertEqual(await self.cmd("XPENDING", "s", "g", "-", "+", "10", "nobody"), [])
        self.assertEqual(await self.cmd("XPENDING", "s", "g", "-", "+", "0"), [])

    async def test_idle_filter(self):
        await self.cmd("XCLAIM", "s", "g", "bob", "0", "1-0", "JUSTID", "IDLE", "90000")
        reply = await self.cmd("XPENDING", "s", "g", "IDLE", "60000", "-", "+", "10")
        self.assertEqual(self.rows(reply), [(b"1-0", b"bob", 1)])
        self.assertGreaterEqual(reply[0][2], 90000)

    async def test_errors(self):
        self.assertError(await self.cmd("XPENDING", "s", "ghost"), "NOGROUP No such key 's' or consumer group")
        self.assertError(await self.cmd("XPENDING", "nokey", "g"), "NOGROUP")
        self.assertError(await self.cmd("XPENDING", "s", "g", "-", "+"), "ERR syntax error")
        self.assertError(await self.cmd("XPENDING", "s", "g", "IDLE"), "ERR syntax error")
        self.assertError(await self.cmd("XPENDING", "s", "g", "-", "+", "x"), "ERR value is not an integer")


class XAutoClaimTests(GroupCommandTestCase):
    async def asyncSetUp(self):
        await self.fill(count=5)
        await self.cmd("XGROUP", "CREATE", "s", "g", "0")
        await self.cmd("XREADGROUP", "GROUP", "g", "alice", "STREAMS", "s", ">")
        self.logged()

    def owners(self):
        group = self.group()
        return {entry_id[0]: group.pending[entry_id].consumer.name for entry_id in group.pending_ids()}

    async def test_claims_idle_entries_in_order(self):
        reply = await self.cmd("XAUTOCLAIM", "s", "g", "bob", "0", "0", "COUNT", "2")
        self.assertEqual(reply, [b"3-0", [[b"1-0", [b"n", b"1"]], [b"2-0", [b"n", b"2"]]], []])
        self.assertEqual(self.owners(), {1: b"bob", 2: b"bob", 3: b"alice", 4: b"alice", 5: b"alice"})
        self.assertEqual(self.group().pending[(1, 0)].deliveries, 2)

    async def test_cursor_walks_the_whole_list(self):
        cursor = b"0"
        seen = []
        for _ in range(5):
            cursor, claimed, _ = await self.cmd("XAUTOCLAIM", "s", "g", "bob", "0", cursor, "COUNT", "2", "JUSTID")
            seen += claimed
            if cursor == b"0-0":
                break
        self.assertEqual(seen, [b"1-0", b"2-0", b"3-0", b"4-0", b"5-0"])
        self.assertEqual(set(self.owners().values()), {b"bob"})
        self.assertEqual(self.group().pending[(5, 0)].deliveries, 1)

    async def test_min_idle_time_skips_fresh_entries(self):
        await self.cmd("XCLAIM", "s", "g", "alice", "0", "2-0", "4-0", "JUSTID", "IDLE", "90000")
        reply = await self.cmd("XAUTOCLAIM", "s", "g", "bob", "60000", "0", "JUSTID")
        self.assertEqual(reply, [b"0-0", [b"2-0", b"4-0"], []])
        self.assertEqual(self.owners(), {1: b"alice", 2: b"bob", 3: b"alice", 4: b"bob", 5: b"alice"})

    async def test_deleted_entries_are_reported_and_dropped(self):
        await self.cmd("XDEL", "s", "2-0", "3-0")
        reply = await self.cmd("XAUTOCLAIM", "s", "g", "bob", "0", "0", "JUSTID")
        self.assertEqual(reply, [b"0-0", [b"1-0", b"4-0", b"5-0"], [b"2-0", b"3-0"]])
        self.assertEqual(sorted(self.owners()), [1, 4, 5])

    async def test_exclusive_start(self):
        reply = await self.cmd("XAUTOCLAIM", "s", "g", "bob", "0", "(3-0", "JUSTID")
        self.assertEqual(reply, [b"0-0", [b"4-0", b"5-0"], []])

    async def test_replaying_the_log_gives_the_same_owners(self):
        await self.cmd("XDEL", "s", "5-0")
        await self.cmd("XAUTOCLAIM", "s", "g", "bob", "0", "2-0", "COUNT", "10")
        commands = self.logged()
        expected = self.owners()
        await self.cmd("XGROUP", "DESTROY", "s", "g")
        await self.cmd("XGROUP", "CREATE", "s", "g", "0")
        await self.cmd("XCLAIM", "s", "g", "alice", "0", "1-0", "2-0", "3-0", "4-0", "FORCE", "JUSTID")
        for command in commands[1:]:
            await self.cmd(*command)
        self.assertEqual(self.owners(), expected)
        self.assertEqual(self.group().pending[(2, 0)].deliveries, 2)

    async def test_errors(self):
        self.assertError(await self.cmd("XAUTOCLAIM", "s", "ghost", "c", "0", "0"), "NOGROUP")
        self.assertError(await self.cmd("XAUTOCLAIM", "s", "g", "c", "x", "0"), "ERR Invalid min-idle-time argument for XAUTOCLAIM")
        self.assertError(await self.cmd("XAUTOCLAIM", "s", "g", "c", "0", "0", "COUNT", "0"), "ERR COUNT must be > 0")
        self.assertError(await self.cmd("XAUTOCLAIM", "s", "g", "c", "0", "0", "BOGUS"), "ERR syntax error")
        self.assertError(await self.cmd("XAUTOCLAIM", "s", "g", "c", "0", "nope"), "ERR Invalid stream ID")


def as_map(flat):
    return dict(zip(flat[::2], flat[1::2]))


class XInfoTests(GroupCommandTestCase):
    async def asyncSetUp(self):
        await self.fill(count=4)
        await self.cmd("XDEL", "s", "1-0")
        await self.cmd("XGROUP", "CREATE", "s", "g", "0")
        await self.cmd("XGROUP", "CREATE", "s", "tail", "$")
        await self.cmd("XREADGROUP", "GROUP", "g", "alice", "COUNT", "2", "STREAMS", "s", ">")
        await self.cmd("XGROUP", "CREATECONSUMER", "s", "g", "idle")

    async def test_stream(self):
        info = as_map(await self.cmd("XINFO", "STREAM", "s"))
        self.assertEqual(info[b"length"], 3)
        self.assertEqual(info[b"last-generated-id"], b"4-0")
        self.assertEqual(info[b"max-deleted-entry-id"], b"1-0")
        self.assertEqual(info[b"entries-added"], 4)
        self.assertEqual(info[b"recorded-first-entry-id"], b"2-0")
        self.assertEqual(info[b"groups"], 2)
        self.assertEqual(info[b"first-entry"], [b"2-0", [b"n", b"2"]])
        self.assertEqual(info[b"last-entry"], [b"4-0", [b"n", b"4"]])

    async def test_empty_stream(self):
        await self.cmd("XGROUP", "CREATE", "empty", "g", "$", "MKSTREAM")
        info = as_map(await self.cmd("XINFO", "STREAM", "empty"))
        self.assertEqual((info[b"length"], info[b"first-entry"], info[b"last-entry"]), (0, None, None))
        self.assertEqual(info[b"recorded-first-entry-id"], b"0-0")

    async def test_groups(self):
        first, second = [as_map(row) for row in await self.cmd("XINFO", "GROUPS", "s")]
        self.assertEqual(
            first,
            {
                b"name": b"g", b"consumers": 2, b"pending": 2,
                b"last-delivered-id": b"3-0", b"entries-read": 3, b"lag": 1,
            },
        )
        self.assertEqual((second[b"name"], second[b"lag"], second[b"entries-read"]), (b"tail", 0, 4))

    async def test_consumers(self):
        alice, idle = [as_map(row) for row in await self.cmd("XINFO", "CONSUMERS", "s", "g")]
        self.assertEqual((alice[b"name"], alice[b"pending"]), (b"alice", 2))
        self.assertTrue(0 <= alice[b"idle"] < 5000 and 0 <= alice[b"inactive"] < 5000)
        self.assertEqual((idle[b"name"], idle[b"pending"], idle[b"inactive"]), (b"idle", 0, -1))
        self.assertEqual(await self.cmd("XINFO", "CONSUMERS", "s", "tail"), [])

    async def test_errors(self):
        self.assertError(await self.cmd("XINFO", "STREAM", "nokey"), "ERR no such key")
        self.assertError(await self.cmd("XINFO", "GROUPS", "nokey"), "ERR no such key")
        self.assertError(await self.cmd("XINFO", "CONSUMERS", "s", "ghost"), "NOGROUP")
        self.assertError(await self.cmd("XINFO", "CONSUMERS", "s"), "ERR syntax error")
        self.assertError(await self.cmd("XINFO", "BOGUS", "s"), "ERR unknown subcommand")
        self.assertError(await self.cmd("XINFO", "STREAM", "s", "FULL"), "ERR syntax error")


class XSetIdTests(GroupCommandTestCase):
    async def asyncSetUp(self):
        await self.fill()

    async def test_moves_the_last_id_forward(self):
        self.assertEqual(await self.cmd("XSETID", "s", "9-0"), "OK")
        self.assertError(await self.cmd("XADD", "s", "5-0", "a", "b"), "ERR The ID specified in XADD")
        self.assertEqual(await self.cmd("XADD", "s", "9-1", "a", "b"), b"9-1")

    async def test_sets_the_counters(self):
        await self.cmd("XSETID", "s", "3-0", "ENTRIESADDED", "10", "MAXDELETEDID", "2-5")
        info = as_map(await self.cmd("XINFO", "STREAM", "s"))
        self.assertEqual((info[b"entries-added"], info[b"max-deleted-entry-id"]), (10, b"2-5"))

    async def test_rejects_inconsistent_values(self):
        self.assertError(await self.cmd("XSETID", "s", "2-0"), "ERR The ID specified in XSETID is smaller")
        self.assertError(await self.cmd("XSETID", "s", "3-0", "ENTRIESADDED", "2"), "ERR The entries_added")
        self.assertError(await self.cmd("XSETID", "s", "3-0", "MAXDELETEDID", "4-0"), "ERR The ID specified")
        self.assertError(await self.cmd("XSETID", "nokey", "1-0"), "ERR no such key")
        self.assertError(await self.cmd("XSETID", "s", "3-0", "ENTRIESADDED"), "ERR syntax error")
