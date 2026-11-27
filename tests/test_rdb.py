import base64
import struct
import unittest

from app.persistence import listpack, lzf, rdb
from app.persistence.crc64 import crc64
from app.store import List, SortedSet, Store, Stream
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


def round_trip(stream):
    store = Store()
    store.set(b"s", stream)
    entries = rdb.decode(rdb.encode(store))
    return entries[0].value


def raw_id(milliseconds, sequence):
    return struct.pack(">QQ", milliseconds, sequence)


def prefixed(data):
    if len(data) < 64:
        return bytes([len(data)]) + data
    return bytes([0x40 | (len(data) >> 8), len(data) & 0xFF]) + data


def stream_record(kind, nodes, length, last_id, tail=b""):
    body = bytes([kind]) + b"\x01s" + bytes([len(nodes)])
    for master, elements in nodes:
        body += prefixed(raw_id(*master)) + prefixed(listpack.encode(elements))
    body += bytes([length, last_id[0], last_id[1]]) + tail
    return b"REDIS0011\xfe\x00" + body + b"\xff"


class StreamRdbTests(unittest.TestCase):
    def test_entries_and_counters_survive_a_round_trip(self):
        stream = Stream()
        stream.add(b"5-1", [b"a", b"1", b"b", b"2"])
        stream.add(b"5-2", [b"a", b"3", b"b", b"4"])
        stream.add(b"7-0", [b"other", b"x"])
        stream.add(b"900000-3", [b"a", b"", b"b", bytes(range(256))])
        stream.delete([(5, 2)])
        loaded = round_trip(stream)
        self.assertEqual(loaded.entries, stream.entries)
        self.assertEqual(loaded.last_id, (900000, 3))
        self.assertEqual((loaded.entries_added, loaded.max_deleted_id), (4, (5, 2)))

    def test_empty_stream_keeps_its_last_id(self):
        stream = Stream()
        stream.add(b"4-4", [b"a", b"b"])
        stream.trim(0)
        loaded = round_trip(stream)
        self.assertEqual((loaded.entries, loaded.last_id, loaded.entries_added), ([], (4, 4), 1))

    def test_large_streams_are_split_into_nodes(self):
        stream = Stream()
        for index in range(1, 251):
            stream.add(b"%d-%d" % (index // 7 + 1, index), [b"n", b"%d" % index])
        store = Store()
        store.set(b"s", stream)
        data = rdb.encode(store)
        self.assertEqual(data[data.index(b"\x15\x01s") + 3], 3)
        self.assertEqual(rdb.decode(data)[0].value.entries, stream.entries)

    def test_ids_near_the_limits(self):
        top = 2**64 - 1
        stream = Stream()
        stream.add(b"1-%d" % top, [b"a", b"b"])
        stream.add(b"%d-0" % top, [b"a", b"b"])
        stream.add(b"%d-%d" % (top, top), [b"a", b"b"])
        self.assertEqual([entry[0] for entry in round_trip(stream).entries], [(1, top), (top, 0), (top, top)])

    def test_consumer_groups_survive_a_round_trip(self):
        stream = Stream()
        for sequence in range(1, 5):
            stream.add(b"%d-0" % sequence, [b"n", b"%d" % sequence])
        group = stream.create_group(b"workers", (3, 0))
        alice, _ = group.ensure_consumer(b"alice", 1000)
        bob, _ = group.ensure_consumer(b"bob", 2000)
        alice.active_at = 1500
        group.deliver((1, 0), alice, 1111, 3)
        group.deliver((3, 0), bob, 2222, 1)
        stream.create_group(b"idle", (0, 0), 0)
        loaded = round_trip(stream)
        self.assertEqual(sorted(loaded.groups), [b"idle", b"workers"])
        twin = loaded.groups[b"workers"]
        self.assertEqual((twin.last_id, twin.entries_read), ((3, 0), 3))
        self.assertEqual(twin.pending_ids(), [(1, 0), (3, 0)])
        first = twin.pending[(1, 0)]
        self.assertEqual((first.consumer.name, first.delivered_at, first.deliveries), (b"alice", 1111, 3))
        self.assertEqual(twin.pending[(3, 0)].consumer.name, b"bob")
        self.assertEqual((twin.consumers[b"alice"].seen_at, twin.consumers[b"alice"].active_at), (1000, 1500))
        self.assertEqual((twin.consumers[b"bob"].seen_at, twin.consumers[b"bob"].active_at), (2000, -1))
        self.assertEqual(twin.consumers[b"bob"].pending, {(3, 0)})
        self.assertEqual(loaded.groups[b"idle"].pending, {})

    def test_reads_the_original_stream_layout(self):
        node = [2, 1, 2, b"a", b"b", 0]
        node += [2, 0, 0, b"1", 17, 5]
        node += [3, 0, 1, b"gone", b"gone", 5]
        node += [0, 4, -2, 1, b"c", -300, 6]
        data = stream_record(15, [((10, 5), node)], 2, (14, 3), b"\x00")
        stream = rdb.decode(data)[0].value
        self.assertEqual(
            stream.entries,
            [((10, 5), [b"a", b"1", b"b", b"17"]), ((14, 3), [b"c", b"-300"])],
        )
        self.assertEqual((stream.last_id, stream.entries_added, stream.groups), ((14, 3), 2, {}))

    def test_reads_the_second_stream_layout_with_a_group(self):
        node = [1, 0, 1, b"k", 0, 2, 0, 0, b"v", 4]
        tail = b"\x01\x00" + b"\x00\x00" + b"\x09" + b"\x01"
        tail += b"\x01g" + b"\x01\x00" + b"\x01" + b"\x01"
        tail += raw_id(1, 0) + struct.pack("<q", 4242) + b"\x02"
        tail += b"\x01" + b"\x01c" + struct.pack("<q", 99) + b"\x01" + raw_id(1, 0)
        stream = rdb.decode(stream_record(19, [((1, 0), node)], 1, (1, 0), tail))[0].value
        self.assertEqual(stream.entries, [((1, 0), [b"k", b"v"])])
        self.assertEqual(stream.entries_added, 9)
        pending = stream.groups[b"g"].pending[(1, 0)]
        self.assertEqual((pending.consumer.name, pending.delivered_at, pending.deliveries), (b"c", 4242, 2))
        self.assertEqual(stream.groups[b"g"].consumers[b"c"].seen_at, 99)

    def test_corrupt_streams_are_rejected(self):
        node = [1, 0, 1, b"k", 0, 2, 0, 0, b"v", 4]
        good = stream_record(15, [((1, 0), node)], 1, (1, 0), b"\x00")
        self.assertEqual(len(rdb.decode(good)), 1)
        for data in (
            stream_record(15, [((1, 0), node)], 2, (1, 0), b"\x00"),
            stream_record(15, [((1, 0), node[:-2])], 1, (1, 0), b"\x00"),
            stream_record(15, [((1, 0), [b"x"])], 1, (1, 0), b"\x00"),
            good.replace(b"\x81k", b"\xf5k"),
        ):
            with self.assertRaises(rdb.RdbError):
                rdb.decode(data)


def record(kind, payload):
    return b"REDIS0011\xfe\x00" + bytes([kind]) + b"\x01k" + payload + b"\xff"


def packed(elements):
    return prefixed(listpack.encode(elements))


class CompactEncodingTests(unittest.TestCase):
    def value(self, kind, payload):
        return rdb.decode(record(kind, payload))[0].value

    def test_listpack_hash(self):
        self.assertEqual(
            self.value(16, packed([b"name", b"redis", b"port", 6379])),
            {b"name": b"redis", b"port": b"6379"},
        )
        self.assertEqual(self.value(16, b"\x0d" + bytes.fromhex("0d0000000200816602817602ff")), {b"f": b"v"})

    def test_listpack_sorted_set(self):
        zset = self.value(17, packed([b"a", 1, b"b", b"2.5", b"c", b"-inf", b"d", b"inf"]))
        self.assertEqual(
            list(zset.list), [(b"c", float("-inf")), (b"a", 1.0), (b"b", 2.5), (b"d", float("inf"))]
        )

    def test_listpack_set(self):
        self.assertEqual(self.value(20, packed([b"x", 7, b"y"])), {b"x", b"7", b"y"})

    def test_quicklist_with_packed_and_plain_nodes(self):
        payload = b"\x03" + b"\x02" + packed([b"a", 1]) + b"\x01" + prefixed(b"big") + b"\x02" + packed([b"z"])
        self.assertEqual(list(self.value(18, payload)), [b"a", b"1", b"big", b"z"])

    def test_intset_widths(self):
        for width, numbers in ((2, [-5, 0, 300]), (4, [-70000, 70000]), (8, [-(2**40), 2**40])):
            blob = struct.pack("<II", width, len(numbers))
            blob += b"".join(number.to_bytes(width, "little", signed=True) for number in numbers)
            self.assertEqual(self.value(11, prefixed(blob)), {b"%d" % number for number in numbers})

    def test_compressed_listpack(self):
        raw = listpack.encode([b"a" * 24, b"v"])
        chunks = [raw[start:start + 32] for start in range(0, len(raw), 32)]
        compressed = b"".join(bytes([len(chunk) - 1]) + chunk for chunk in chunks)
        self.assertEqual(lzf.decompress(compressed, len(raw)), raw)
        payload = b"\xc3" + bytes([len(compressed), len(raw)]) + compressed
        self.assertEqual(self.value(16, payload), {b"a" * 24: b"v"})

    def test_rejects_corrupt_compact_values(self):
        for kind, payload in (
            (16, packed([b"only-a-field"])),
            (16, prefixed(b"not a listpack")),
            (17, packed([b"member", b"score"])),
            (18, b"\x01\x07" + packed([b"a"])),
            (11, prefixed(struct.pack("<II", 3, 1) + b"abc")),
            (11, prefixed(struct.pack("<II", 2, 2) + b"ab")),
            (11, prefixed(b"abc")),
        ):
            with self.assertRaises(rdb.RdbError):
                rdb.decode(record(kind, payload))
