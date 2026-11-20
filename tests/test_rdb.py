import base64
import struct
import unittest

from app.persistence import lzf, rdb
from app.persistence.crc64 import crc64
from app.store import List, SortedSet, Store
from app.util import now_ms

EMPTY_RDB = base64.b64decode(
    "UkVESVMwMDEx+glyZWRpcy12ZXIFNy4yLjD6CnJlZGlzLWJpdHPAQPoFY3RpbWXCbQi8ZfoIdXNlZC1tZW3CsMQQAPoI"
    "YW9mLWJhc2XAAP/wbjv+wP9aog=="
)
SIMPLE_RDB = b"REDIS0011\xfe\x00\xfb\x01\x00\x00\x03foo\x03bar\xff" + bytes(8)


def with_checksum(body):
    return body + struct.pack("<Q", crc64(body))


VALID = with_checksum(b"REDIS0011\xff")
CORRUPT_CHECKSUM = VALID[:-1] + bytes([VALID[-1] ^ 0xFF])


class Crc64Tests(unittest.TestCase):
    def test_reference_value(self):
        self.assertEqual(crc64(b"123456789"), 0xE9C6D914C4B8D9CA)

    def test_matches_checksum_written_by_redis(self):
        self.assertEqual(struct.unpack("<Q", EMPTY_RDB[-8:])[0], crc64(EMPTY_RDB[:-8]))


class RdbDecodeTests(unittest.TestCase):
    def test_empty_snapshot(self):
        self.assertEqual(rdb.decode(EMPTY_RDB), [])

    def test_single_string_key(self):
        entries = rdb.decode(SIMPLE_RDB)
        self.assertEqual(len(entries), 1)
        self.assertEqual((entries[0].key, entries[0].value, entries[0].expires_at), (b"foo", b"bar", None))

    def test_select_opcode_sets_the_database(self):
        body = b"REDIS0011\xfe\x00\x00\x01a\x011\xfe\x05\x00\x01b\x012\xff"
        entries = rdb.decode(with_checksum(body))
        self.assertEqual([(entry.db, entry.key) for entry in entries], [(0, b"a"), (5, b"b")])

    def test_expiry_opcodes(self):
        body = b"REDIS0011\xfe\x00"
        body += b"\xfc" + struct.pack("<Q", 1700000000123) + b"\x00\x01a\x011"
        body += b"\xfd" + struct.pack("<I", 1700000000) + b"\x00\x01b\x012"
        body += b"\x00\x01c\x013\xff"
        entries = rdb.decode(with_checksum(body))
        self.assertEqual(
            [(entry.key, entry.expires_at) for entry in entries],
            [(b"a", 1700000000123), (b"b", 1700000000000), (b"c", None)],
        )

    def test_integer_encoded_strings(self):
        body = b"REDIS0011\xfe\x00"
        body += b"\x00\x01a\xc0\xfb"
        body += b"\x00\x01b\xc1" + struct.pack("<h", 1000)
        body += b"\x00\x01c\xc2" + struct.pack("<i", -70000)
        entries = rdb.decode(body + b"\xff")
        self.assertEqual([entry.value for entry in entries], [b"-5", b"1000", b"-70000"])

    def test_length_encodings(self):
        medium = b"x" * 300
        large = b"y" * 70000
        body = b"REDIS0011\xfe\x00"
        body += b"\x00\x01a" + b"\x41\x2c" + medium
        body += b"\x00\x01b" + b"\x80" + struct.pack(">I", len(large)) + large
        entries = rdb.decode(body + b"\xff")
        self.assertEqual([entry.value for entry in entries], [medium, large])

    def test_lzf_compressed_string(self):
        compressed = b"\x00a\x60\x00"
        self.assertEqual(lzf.decompress(compressed, 6), b"aaaaaa")
        body = b"REDIS0011\xfe\x00\x00\x01k\xc3" + bytes([len(compressed), 6]) + compressed + b"\xff"
        self.assertEqual(rdb.decode(body)[0].value, b"aaaaaa")

    def test_rejects_bad_input(self):
        for data in (
            b"RUBBISH00",
            b"REDIS00xx",
            b"REDIS9999",
            b"REDIS0011\xfe\x00\x00\x03fo",
            b"REDIS0011\xfe\x00\x63\x01a\x01b\xff",
            CORRUPT_CHECKSUM,
        ):
            with self.assertRaises(rdb.RdbError):
                rdb.decode(data)


class RdbRoundTripTests(unittest.TestCase):
    def test_all_supported_types_survive_a_round_trip(self):
        store = Store()
        deadline = now_ms() + 60000
        store.set(b"text", b"hello", deadline)
        store.set(b"binary", bytes(range(256)))
        store.set(b"list", List([b"a", b"b", b"c"]))
        store.set(b"hash", {b"f1": b"v1", b"f2": b"v2"})
        store.set(b"set", {b"x", b"y"})
        zset = SortedSet()
        zset.list.insert(1.5, b"one")
        zset.list.insert(-2.0, b"two")
        store.set(b"zset", zset)
        loaded = {entry.key: entry for entry in rdb.decode(rdb.encode(store))}
        self.assertEqual(set(loaded), {b"text", b"binary", b"list", b"hash", b"set", b"zset"})
        self.assertEqual((loaded[b"text"].value, loaded[b"text"].expires_at), (b"hello", deadline))
        self.assertEqual(loaded[b"binary"].value, bytes(range(256)))
        self.assertEqual(list(loaded[b"list"].value), [b"a", b"b", b"c"])
        self.assertEqual(loaded[b"hash"].value, {b"f1": b"v1", b"f2": b"v2"})
        self.assertEqual(loaded[b"set"].value, {b"x", b"y"})
        self.assertEqual(list(loaded[b"zset"].value.list), [(b"two", -2.0), (b"one", 1.5)])

    def test_every_database_is_written_under_its_index(self):
        stores = [Store() for _ in range(4)]
        stores[0].set(b"a", b"zero")
        stores[3].set(b"a", b"three")
        stores[3].set(b"b", b"temp", now_ms() + 60000)
        data = rdb.encode(stores)
        entries = sorted((entry.db, entry.key, entry.value) for entry in rdb.decode(data))
        self.assertEqual(entries, [(0, b"a", b"zero"), (3, b"a", b"three"), (3, b"b", b"temp")])

    def test_load_fills_the_matching_stores(self):
        source = [Store() for _ in range(3)]
        source[1].set(b"k", b"one")
        source[2].set(b"k", b"two")
        target = [Store() for _ in range(3)]
        target[0].set(b"stale", b"x")
        self.assertEqual(rdb.load(rdb.encode(source), target), 2)
        self.assertEqual(len(target[0]), 0)
        self.assertEqual(target[1].get(b"k").value, b"one")
        self.assertEqual(target[2].get(b"k").value, b"two")

    def test_load_rejects_databases_beyond_the_configured_count(self):
        source = [Store() for _ in range(3)]
        source[2].set(b"k", b"v")
        target = [Store()]
        target[0].set(b"kept", b"x")
        with self.assertRaises(rdb.RdbError):
            rdb.load(rdb.encode(source), target)
        self.assertEqual(target[0].get(b"kept").value, b"x")

    def test_empty_store_produces_a_valid_snapshot(self):
        data = rdb.encode(Store())
        self.assertTrue(data.startswith(b"REDIS0011"))
        self.assertEqual(rdb.decode(data), [])

    def test_expired_keys_are_not_written(self):
        store = Store()
        store.set(b"dead", b"v", now_ms() - 1)
        self.assertEqual(rdb.decode(rdb.encode(store)), [])
