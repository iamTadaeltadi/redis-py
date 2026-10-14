import random
import unittest

from app.store import SkipList, SortedSet


def build(pairs, seed=7):
    skiplist = SkipList(random.Random(seed))
    for score, member in pairs:
        skiplist.insert(score, member)
    return skiplist


class SkipListTests(unittest.TestCase):
    def test_insert_keeps_score_order(self):
        skiplist = build([(3, b"c"), (1, b"a"), (2, b"b")])
        self.assertEqual(list(skiplist), [(b"a", 1), (b"b", 2), (b"c", 3)])
        self.assertEqual(len(skiplist), 3)

    def test_equal_scores_are_ordered_by_member(self):
        skiplist = build([(1, b"pear"), (1, b"apple"), (1, b"mango")])
        self.assertEqual([member for member, _ in skiplist], [b"apple", b"mango", b"pear"])

    def test_insert_reports_new_members_only(self):
        skiplist = SkipList()
        self.assertTrue(skiplist.insert(1, b"a"))
        self.assertFalse(skiplist.insert(1, b"a"))
        self.assertFalse(skiplist.insert(5, b"a"))
        self.assertEqual(skiplist.score(b"a"), 5)
        self.assertEqual(len(skiplist), 1)

    def test_delete(self):
        skiplist = build([(1, b"a"), (2, b"b"), (3, b"c")])
        self.assertTrue(skiplist.delete(b"b"))
        self.assertFalse(skiplist.delete(b"b"))
        self.assertEqual([member for member, _ in skiplist], [b"a", b"c"])
        self.assertIsNone(skiplist.score(b"b"))

    def test_rank(self):
        skiplist = build([(10, b"a"), (20, b"b"), (30, b"c")])
        self.assertEqual([skiplist.rank(member) for member in (b"a", b"b", b"c")], [0, 1, 2])
        self.assertIsNone(skiplist.rank(b"missing"))

    def test_rank_follows_score_updates(self):
        skiplist = build([(10, b"a"), (20, b"b"), (30, b"c")])
        skiplist.insert(40, b"a")
        self.assertEqual([skiplist.rank(member) for member in (b"b", b"c", b"a")], [0, 1, 2])

    def test_range_by_rank(self):
        skiplist = build([(index, b"m%02d" % index) for index in range(10)])
        self.assertEqual(skiplist.range(2, 4), [(b"m02", 2), (b"m03", 3), (b"m04", 4)])
        self.assertEqual(skiplist.range(9, 20), [(b"m09", 9)])
        self.assertEqual(skiplist.range(10, 20), [])

    def test_range_by_score(self):
        skiplist = build([(index, b"m%d" % index) for index in range(6)])
        self.assertEqual([m for m, _ in skiplist.range_by_score(2, 4)], [b"m2", b"m3", b"m4"])
        self.assertEqual([m for m, _ in skiplist.range_by_score(2, 4, True, True)], [b"m3"])
        self.assertEqual(skiplist.range_by_score(10, 20), [])

    def test_matches_a_sorted_model_under_random_operations(self):
        rng = random.Random(1234)
        skiplist = SkipList(random.Random(99))
        model = {}
        for _ in range(3000):
            member = b"m%d" % rng.randrange(200)
            if rng.random() < 0.3:
                self.assertEqual(skiplist.delete(member), model.pop(member, None) is not None)
            else:
                score = float(rng.randrange(50))
                self.assertEqual(skiplist.insert(score, member), member not in model)
                model[member] = score
        expected = sorted(model.items(), key=lambda item: (item[1], item[0]))
        self.assertEqual(list(skiplist), expected)
        for index, (member, _) in enumerate(expected):
            self.assertEqual(skiplist.rank(member), index)
        self.assertEqual(skiplist.range(0, len(expected) - 1), expected)

    def test_sorted_set_clone_is_independent(self):
        zset = SortedSet()
        zset.list.insert(1, b"a")
        copy = zset.clone()
        copy.list.insert(2, b"b")
        self.assertEqual((len(zset), len(copy)), (1, 2))
