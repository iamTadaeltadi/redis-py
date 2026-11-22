import unittest

from app.store import Stream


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
