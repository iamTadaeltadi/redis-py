import unittest

from app.errors import RedisError
from app.util import format_float, parse_float, parse_int
from app.util import normalize_range


class NumberTests(unittest.TestCase):
    def test_parse_int(self):
        self.assertEqual(parse_int(b"42"), 42)
        self.assertEqual(parse_int(b"-7"), -7)
        self.assertEqual(parse_int(b"9223372036854775807"), 2**63 - 1)

    def test_parse_int_rejects_malformed_input(self):
        for raw in (b"", b"1.5", b"1_000", b" 1", b"+1", b"abc", b"9223372036854775808"):
            with self.assertRaises(RedisError):
                parse_int(raw)

    def test_parse_float(self):
        self.assertEqual(parse_float(b"1.5"), 1.5)
        self.assertEqual(parse_float(b"-2"), -2.0)
        self.assertEqual(parse_float(b"1e3"), 1000.0)
        self.assertEqual(parse_float(b"+inf"), float("inf"))
        self.assertEqual(parse_float(b"-inf"), float("-inf"))

    def test_parse_float_rejects_malformed_input(self):
        for raw in (b"", b"nan", b"1_0", b"abc", b"1.2.3", b" 1"):
            with self.assertRaises(RedisError):
                parse_float(raw)

    def test_format_float(self):
        self.assertEqual(format_float(3.0), b"3")
        self.assertEqual(format_float(-0.5), b"-0.5")
        self.assertEqual(format_float(10.25), b"10.25")
        self.assertEqual(format_float(float("inf")), b"inf")
        self.assertEqual(format_float(float("-inf")), b"-inf")


class RangeTests(unittest.TestCase):
    def test_positive_indexes(self):
        self.assertEqual(normalize_range(0, 2, 5), (0, 2))

    def test_negative_indexes(self):
        self.assertEqual(normalize_range(-3, -1, 5), (2, 4))

    def test_clamps_out_of_range_indexes(self):
        self.assertEqual(normalize_range(-100, 100, 5), (0, 4))

    def test_empty_ranges(self):
        self.assertIsNone(normalize_range(3, 1, 5))
        self.assertIsNone(normalize_range(5, 9, 5))
        self.assertIsNone(normalize_range(0, -1, 0))
