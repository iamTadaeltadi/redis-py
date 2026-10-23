import unittest

from app.errors import RedisError
from app.store import Stream


class StreamStructureTests(unittest.TestCase):
    def test_explicit_ids_must_increase(self):
        stream = Stream()
        self.assertEqual(stream.add(b"1-1", [b"a", b"1"]), (1, 1))
        self.assertEqual(stream.add(b"1-2", [b"a", b"2"]), (1, 2))
        with self.assertRaises(RedisError):
            stream.add(b"1-2", [b"a", b"3"])
        with self.assertRaises(RedisError):
            stream.add(b"0-5", [b"a", b"3"])

    def test_zero_id_is_rejected(self):
        with self.assertRaises(RedisError):
            Stream().add(b"0-0", [b"a", b"1"])

    def test_sequence_wildcard(self):
        stream = Stream()
        self.assertEqual(stream.add(b"0-*", []), (0, 1))
        self.assertEqual(stream.add(b"5-*", []), (5, 0))
        self.assertEqual(stream.add(b"5-*", []), (5, 1))

    def test_full_wildcard_is_monotonic(self):
        stream = Stream()
        first = stream.add(b"*", [])
        second = stream.add(b"*", [])
        self.assertLess(first, second)

    def test_malformed_ids(self):
        for spec in (b"abc", b"1-x", b"-1-1", b""):
            with self.assertRaises(RedisError):
                Stream().add(spec, [])

    def test_range_is_inclusive(self):
        stream = Stream()
        for sequence in range(1, 6):
            stream.add(b"1-%d" % sequence, [])
        ids = [entry_id for entry_id, _ in stream.range((1, 2), (1, 4))]
        self.assertEqual(ids, [(1, 2), (1, 3), (1, 4)])
        self.assertEqual(len(stream.range((1, 2), (1, 4), count=2)), 2)
        newest = stream.range((0, 0), (9, 9), reverse=True)[0][0]
        self.assertEqual(newest, (1, 5))

    def test_after_is_exclusive(self):
        stream = Stream()
        stream.add(b"1-1", [])
        stream.add(b"2-1", [])
        self.assertEqual([entry_id for entry_id, _ in stream.after((1, 1))], [(2, 1)])
        self.assertEqual(stream.after((2, 1)), [])
