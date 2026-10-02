import unittest

from app.store import List


class ListStructureTests(unittest.TestCase):
    def test_rpush_appends_in_order(self):
        values = List()
        self.assertEqual(values.rpush(b"a", b"b", b"c"), 3)
        self.assertEqual(list(values), [b"a", b"b", b"c"])

    def test_lpush_prepends_one_by_one(self):
        values = List([b"c"])
        values.lpush(b"b", b"a")
        self.assertEqual(list(values), [b"a", b"b", b"c"])

    def test_lrange_is_inclusive(self):
        values = List([b"a", b"b", b"c", b"d"])
        self.assertEqual(values.lrange(1, 2), [b"b", b"c"])

    def test_pop_from_both_ends(self):
        values = List([b"a", b"b", b"c", b"d"])
        self.assertEqual(values.lpop(), [b"a"])
        self.assertEqual(values.rpop(2), [b"d", b"c"])
        self.assertEqual(values.lpop(5), [b"b"])
        self.assertEqual(len(values), 0)

    def test_clone_is_independent(self):
        values = List([b"a"])
        copy = values.clone()
        copy.rpush(b"b")
        self.assertEqual(len(values), 1)
