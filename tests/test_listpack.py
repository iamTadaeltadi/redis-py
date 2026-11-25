import struct
import unittest

from app.persistence import listpack
from app.persistence.listpack import ListpackError

FIELD_VALUE = bytes.fromhex("0d0000000200816602817602ff")


class ListpackTests(unittest.TestCase):
    def test_matches_the_redis_layout(self):
        self.assertEqual(listpack.encode([b"f", b"v"]), FIELD_VALUE)
        self.assertEqual(listpack.decode(FIELD_VALUE), [b"f", b"v"])

    def test_empty_listpack(self):
        data = listpack.encode([])
        self.assertEqual(data, bytes.fromhex("070000000000ff"))
        self.assertEqual(listpack.decode(data), [])

    def test_integer_encodings(self):
        cases = {
            0: "00", 127: "7f", 128: "c080", 4095: "cfff", -1: "dfff", -4096: "d000",
            4096: "f10010", -32768: "f10080", 32768: "f2008000", -8388608: "f2000080",
            8388608: "f300008000", -(1 << 31): "f300000080",
            1 << 31: "f40000008000000000", -(1 << 63): "f40000000000000080",
        }
        for value, expected in cases.items():
            data = listpack.encode([value])
            entry = bytes.fromhex(expected)
            self.assertEqual(data[6:6 + len(entry)], entry, value)
            self.assertEqual(data[6 + len(entry)], len(entry), value)
            self.assertEqual(listpack.decode(data), [value])

    def test_string_encodings(self):
        for size, prefix in ((0, b"\x80"), (63, b"\xbf"), (64, b"\xe0\x40"), (4095, b"\xef\xff")):
            data = listpack.encode([b"x" * size])
            self.assertTrue(data[6:].startswith(prefix), size)
            self.assertEqual(listpack.decode(data), [b"x" * size])
        large = b"y" * 70000
        data = listpack.encode([large])
        self.assertEqual(data[6:11], b"\xf0" + struct.pack("<I", 70000))
        self.assertEqual(listpack.decode(data), [large])

    def test_back_lengths_grow_with_the_entry(self):
        for size, width in ((100, 1), (200, 2), (20000, 3), (3000000, 4)):
            payload = b"z" * size
            data = listpack.encode([payload, 5])
            self.assertEqual(listpack.decode(data), [payload, 5])
            header = 1 if size < 64 else 2 if size < 4096 else 5
            self.assertEqual(len(data), 6 + header + size + width + 2 + 1, size)

    def test_two_byte_back_length_layout(self):
        data = listpack.encode([b"q" * 200])
        self.assertEqual(data[-3:-1], bytes([202 >> 7, (202 & 127) | 128]))

    def test_mixed_round_trip(self):
        elements = [3, 0, 2, b"name", b"age", 0, 2, -7, 99999, b"", b"\x00\xff" * 40, 1 << 40]
        data = listpack.encode(elements)
        self.assertEqual(struct.unpack_from("<IH", data), (len(data), len(elements)))
        self.assertEqual(listpack.decode(data), elements)

    def test_rejects_corrupt_input(self):
        good = listpack.encode([b"abc", 5])
        for data in (
            b"",
            good[:-1],
            good[:-1] + b"\x00",
            good[:6] + b"\xf5" + good[7:],
            struct.pack("<IH", 9, 1) + b"\x85a\xff",
        ):
            with self.assertRaises(ListpackError):
                listpack.decode(data)
        with self.assertRaises(ListpackError):
            listpack.encode([1 << 64])
