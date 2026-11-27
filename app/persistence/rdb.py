import struct
from dataclasses import dataclass

from app.persistence import listpack, lzf
from app.persistence.crc64 import crc64
from app.store import List, SortedSet, Store, Stream

MAGIC = b"REDIS"
VERSION = b"0011"
MAX_VERSION = 12

OPCODE_IDLE = 0xF8
OPCODE_FREQ = 0xF9
OPCODE_AUX = 0xFA
OPCODE_RESIZE_DB = 0xFB
OPCODE_EXPIRE_MS = 0xFC
OPCODE_EXPIRE_S = 0xFD
OPCODE_SELECT_DB = 0xFE
OPCODE_EOF = 0xFF

TYPE_STRING = 0
TYPE_LIST = 1
TYPE_SET = 2
TYPE_ZSET = 3
TYPE_HASH = 4
TYPE_ZSET_2 = 5
TYPE_SET_INTSET = 11
TYPE_STREAM = 15
TYPE_HASH_LISTPACK = 16
TYPE_ZSET_LISTPACK = 17
TYPE_LIST_QUICKLIST_2 = 18
TYPE_SET_LISTPACK = 20
QUICKLIST_PLAIN = 1
QUICKLIST_PACKED = 2
INTSET_HEADER = struct.Struct("<II")
TYPE_STREAM_2 = 19
TYPE_STREAM_3 = 21
STREAM_TYPES = (TYPE_STREAM, TYPE_STREAM_2, TYPE_STREAM_3)

ENTRY_DELETED = 1
ENTRY_SAME_FIELDS = 2
NODE_ENTRIES = 100
ID_MASK = (1 << 64) - 1
RAW_ID = struct.Struct(">QQ")
TIMESTAMP = struct.Struct("<q")


class RdbError(Exception):
    pass


@dataclass
class RdbEntry:
    key: bytes
    value: object
    expires_at: int = None
    db: int = 0


class Reader:
    def __init__(self, data):
        self._data = data
        self.position = 0

    def read(self, size):
        end = self.position + size
        if end > len(self._data):
            raise RdbError("unexpected end of RDB data")
        chunk = self._data[self.position:end]
        self.position = end
        return chunk

    def byte(self):
        return self.read(1)[0]

    def length(self):
        first = self.byte()
        kind = first >> 6
        if kind == 0:
            return first & 0x3F, False
        if kind == 1:
            return ((first & 0x3F) << 8) | self.byte(), False
        if kind == 3:
            return first & 0x3F, True
        if first == 0x80:
            return struct.unpack(">I", self.read(4))[0], False
        if first == 0x81:
            return struct.unpack(">Q", self.read(8))[0], False
        raise RdbError("invalid length encoding: 0x%02X" % first)

    def size(self):
        value, special = self.length()
        if special:
            raise RdbError("unexpected special length encoding")
        return value

    def string(self):
        value, special = self.length()
        if not special:
            return self.read(value)
        if value == 0:
            return b"%d" % struct.unpack("<b", self.read(1))[0]
        if value == 1:
            return b"%d" % struct.unpack("<h", self.read(2))[0]
        if value == 2:
            return b"%d" % struct.unpack("<i", self.read(4))[0]
        if value == 3:
            compressed_length = self.size()
            original_length = self.size()
            try:
                return lzf.decompress(self.read(compressed_length), original_length)
            except (ValueError, IndexError) as exc:
                raise RdbError("corrupt LZF string: %s" % exc) from exc
        raise RdbError("unsupported string encoding: %d" % value)

    def double(self):
        length = self.byte()
        if length == 255:
            return float("-inf")
        if length == 254:
            return float("inf")
        if length == 253:
            return float("nan")
        return float(self.read(length))


def _read_header(reader):
    header = reader.read(9)
    if header[:5] != MAGIC:
        raise RdbError("invalid redis magic string")
    if not header[5:].isdigit():
        raise RdbError("invalid RDB version")
    version = int(header[5:])
    if not 1 <= version <= MAX_VERSION:
        raise RdbError("unsupported RDB version: %d" % version)


def _read_sorted_set(reader, kind):
    zset = SortedSet()
    for _ in range(reader.size()):
        member = reader.string()
        if kind == TYPE_ZSET:
            score = reader.double()
        else:
            score = struct.unpack("<d", reader.read(8))[0]
        zset.list.insert(score, member)
    return zset


def _read_hash(reader):
    fields = {}
    for _ in range(reader.size()):
        field = reader.string()
        fields[field] = reader.string()
    return fields


def _as_bytes(element):
    return element if isinstance(element, bytes) else b"%d" % element


def _unpack(reader):
    try:
        return [_as_bytes(element) for element in listpack.decode(reader.string())]
    except ValueError as exc:
        raise RdbError("corrupt listpack: %s" % exc) from exc


def _pairs(elements):
    if len(elements) % 2:
        raise RdbError("listpack holds an odd number of elements")
    return zip(elements[::2], elements[1::2])


def _read_packed_sorted_set(reader):
    zset = SortedSet()
    for member, score in _pairs(_unpack(reader)):
        try:
            zset.list.insert(float(score), member)
        except ValueError as exc:
            raise RdbError("invalid sorted set score: %r" % score) from exc
    return zset


def _read_quicklist(reader):
    items = []
    for _ in range(reader.size()):
        container = reader.size()
        if container == QUICKLIST_PLAIN:
            items.append(reader.string())
        elif container == QUICKLIST_PACKED:
            items += _unpack(reader)
        else:
            raise RdbError("unknown quicklist container: %d" % container)
    return List(items)


def _read_intset(reader):
    data = reader.string()
    if len(data) < INTSET_HEADER.size:
        raise RdbError("truncated intset")
    width, count = INTSET_HEADER.unpack_from(data)
    if width not in (2, 4, 8) or len(data) != INTSET_HEADER.size + width * count:
        raise RdbError("corrupt intset")
    members = set()
    for start in range(INTSET_HEADER.size, len(data), width):
        members.add(b"%d" % int.from_bytes(data[start:start + width], "little", signed=True))
    return members


def _read_stream_node(stream, master_key, elements):
    master_ms, master_sequence = RAW_ID.unpack(master_key)
    cursor = iter(elements)
    live = next(cursor)
    deleted = next(cursor)
    master_fields = [_as_bytes(next(cursor)) for _ in range(next(cursor))]
    next(cursor)
    for _ in range(live + deleted):
        flags = next(cursor)
        milliseconds = (master_ms + next(cursor)) & ID_MASK
        sequence = (master_sequence + next(cursor)) & ID_MASK
        fields = []
        if flags & ENTRY_SAME_FIELDS:
            for name in master_fields:
                fields += [name, _as_bytes(next(cursor))]
        else:
            for _ in range(next(cursor)):
                fields += [_as_bytes(next(cursor)), _as_bytes(next(cursor))]
        next(cursor)
        if not flags & ENTRY_DELETED:
            stream.entries.append(((milliseconds, sequence), fields))


def _read_stream_group(reader, kind, stream):
    name = reader.string()
    last_id = (reader.size(), reader.size())
    entries_read = reader.size() if kind >= TYPE_STREAM_2 else None
    if entries_read is not None and entries_read > 1 << 62:
        entries_read = None
    group = stream.create_group(name, last_id, entries_read)
    deliveries = {}
    for _ in range(reader.size()):
        entry_id = RAW_ID.unpack(reader.read(16))
        delivered_at = TIMESTAMP.unpack(reader.read(8))[0]
        deliveries[entry_id] = (delivered_at, reader.size())
    for _ in range(reader.size()):
        consumer, _ = group.ensure_consumer(reader.string(), TIMESTAMP.unpack(reader.read(8))[0])
        if kind >= TYPE_STREAM_3:
            consumer.active_at = TIMESTAMP.unpack(reader.read(8))[0]
        for _ in range(reader.size()):
            entry_id = RAW_ID.unpack(reader.read(16))
            group.deliver(entry_id, consumer, *deliveries[entry_id])


def _read_stream(reader, kind):
    stream = Stream()
    try:
        for _ in range(reader.size()):
            master_key = reader.string()
            _read_stream_node(stream, master_key, listpack.decode(reader.string()))
        length = reader.size()
        stream.last_id = (reader.size(), reader.size())
        stream.entries_added = length
        if kind >= TYPE_STREAM_2:
            reader.size()
            reader.size()
            stream.max_deleted_id = (reader.size(), reader.size())
            stream.entries_added = reader.size()
        for _ in range(reader.size()):
            _read_stream_group(reader, kind, stream)
    except (ValueError, KeyError, StopIteration, struct.error) as exc:
        raise RdbError("corrupt stream: %r" % exc) from exc
    if length != len(stream.entries):
        raise RdbError("stream length does not match its entries")
    return stream


def _read_value(reader, kind):
    if kind == TYPE_STRING:
        return reader.string()
    if kind == TYPE_LIST:
        return List([reader.string() for _ in range(reader.size())])
    if kind == TYPE_SET:
        return {reader.string() for _ in range(reader.size())}
    if kind == TYPE_HASH:
        return _read_hash(reader)
    if kind in (TYPE_ZSET, TYPE_ZSET_2):
        return _read_sorted_set(reader, kind)
    if kind in STREAM_TYPES:
        return _read_stream(reader, kind)
    if kind == TYPE_HASH_LISTPACK:
        return dict(_pairs(_unpack(reader)))
    if kind == TYPE_ZSET_LISTPACK:
        return _read_packed_sorted_set(reader)
    if kind == TYPE_LIST_QUICKLIST_2:
        return _read_quicklist(reader)
    if kind == TYPE_SET_LISTPACK:
        return set(_unpack(reader))
    if kind == TYPE_SET_INTSET:
        return _read_intset(reader)
    raise RdbError("unsupported value type: 0x%02X" % kind)


def _verify_checksum(data, reader):
    body_end = reader.position
    if len(data) - body_end < 8:
        return
    expected = struct.unpack("<Q", reader.read(8))[0]
    if expected and expected != crc64(data[:body_end]):
        raise RdbError("RDB checksum mismatch")


def decode(data):
    reader = Reader(data)
    _read_header(reader)
    entries = []
    expires_at = None
    database = 0
    while True:
        opcode = reader.byte()
        if opcode == OPCODE_EOF:
            break
        if opcode == OPCODE_AUX:
            reader.string()
            reader.string()
        elif opcode == OPCODE_SELECT_DB:
            database = reader.size()
        elif opcode == OPCODE_RESIZE_DB:
            reader.size()
            reader.size()
        elif opcode == OPCODE_EXPIRE_MS:
            expires_at = struct.unpack("<Q", reader.read(8))[0]
        elif opcode == OPCODE_EXPIRE_S:
            expires_at = struct.unpack("<I", reader.read(4))[0] * 1000
        elif opcode == OPCODE_IDLE:
            reader.size()
        elif opcode == OPCODE_FREQ:
            reader.byte()
        else:
            key = reader.string()
            entries.append(RdbEntry(key, _read_value(reader, opcode), expires_at, database))
            expires_at = None
    _verify_checksum(data, reader)
    return entries


def _length(value):
    if value < 1 << 6:
        return bytes([value])
    if value < 1 << 14:
        return bytes([0x40 | (value >> 8), value & 0xFF])
    if value < 1 << 32:
        return b"\x80" + struct.pack(">I", value)
    return b"\x81" + struct.pack(">Q", value)


def _string(data):
    return _length(len(data)) + data


def _signed(value):
    value &= ID_MASK
    return value - (1 << 64) if value >> 63 else value


def _id_lengths(entry_id):
    return _length(entry_id[0]) + _length(entry_id[1])


def _encode_stream_node(entries):
    master_id = entries[0][0]
    master_fields = entries[0][1][::2]
    elements = [len(entries), 0, len(master_fields)] + master_fields + [0]
    for entry_id, fields in entries:
        names = fields[::2]
        same = names == master_fields
        elements.append(ENTRY_SAME_FIELDS if same else 0)
        elements.append(_signed(entry_id[0] - master_id[0]))
        elements.append(_signed(entry_id[1] - master_id[1]))
        if same:
            elements += fields[1::2]
            elements.append(len(names) + 3)
        else:
            elements.append(len(names))
            elements += fields
            elements.append(2 * len(names) + 4)
    return _string(RAW_ID.pack(*master_id)) + _string(listpack.encode(elements))


def _encode_stream_group(name, group):
    body = bytearray(_string(name) + _id_lengths(group.last_id) + _length(group.entries_read))
    body += _length(len(group.pending))
    for entry_id in group.pending_ids():
        pending = group.pending[entry_id]
        body += RAW_ID.pack(*entry_id) + TIMESTAMP.pack(pending.delivered_at)
        body += _length(pending.deliveries)
    body += _length(len(group.consumers))
    for consumer_name in sorted(group.consumers):
        consumer = group.consumers[consumer_name]
        body += _string(consumer_name)
        body += TIMESTAMP.pack(consumer.seen_at) + TIMESTAMP.pack(consumer.active_at)
        body += _length(len(consumer.pending))
        for entry_id in sorted(consumer.pending):
            body += RAW_ID.pack(*entry_id)
    return body


def _encode_stream(stream):
    entries = stream.entries
    nodes = [entries[start:start + NODE_ENTRIES] for start in range(0, len(entries), NODE_ENTRIES)]
    body = bytearray(_length(len(nodes)))
    for node in nodes:
        body += _encode_stream_node(node)
    body += _length(len(entries))
    body += _id_lengths(stream.last_id) + _id_lengths(stream.first_id)
    body += _id_lengths(stream.max_deleted_id) + _length(stream.entries_added)
    body += _length(len(stream.groups))
    for name in sorted(stream.groups):
        body += _encode_stream_group(name, stream.groups[name])
    return bytes(body)


def _encode_value(value):
    if isinstance(value, bytes):
        return TYPE_STRING, _string(value)
    if isinstance(value, List):
        return TYPE_LIST, _length(len(value)) + b"".join(_string(item) for item in value)
    if isinstance(value, set):
        return TYPE_SET, _length(len(value)) + b"".join(_string(item) for item in sorted(value))
    if isinstance(value, dict):
        body = b"".join(_string(field) + _string(item) for field, item in value.items())
        return TYPE_HASH, _length(len(value)) + body
    if isinstance(value, SortedSet):
        body = b"".join(
            _string(member) + struct.pack("<d", score) for member, score in value.list
        )
        return TYPE_ZSET_2, _length(len(value)) + body
    if isinstance(value, Stream):
        return TYPE_STREAM_3, _encode_stream(value)
    return None


def _encode_store(store):
    records = []
    expiring = 0
    for key in store.keys():
        entry = store.get(key)
        encoded = _encode_value(entry.value)
        if encoded is None:
            continue
        record = bytearray()
        if entry.expires_at is not None:
            record.append(OPCODE_EXPIRE_MS)
            record += struct.pack("<Q", entry.expires_at)
            expiring += 1
        record.append(encoded[0])
        record += _string(key) + encoded[1]
        records.append(record)
    return records, expiring


def encode(stores):
    if isinstance(stores, Store):
        stores = [stores]
    body = bytearray(MAGIC + VERSION)
    body.append(OPCODE_AUX)
    body += _string(b"redis-ver") + _string(b"7.4.0")
    for index, store in enumerate(stores):
        records, expiring = _encode_store(store)
        if not records:
            continue
        body.append(OPCODE_SELECT_DB)
        body += _length(index)
        body.append(OPCODE_RESIZE_DB)
        body += _length(len(records)) + _length(expiring)
        for record in records:
            body += record
    body.append(OPCODE_EOF)
    body += struct.pack("<Q", crc64(bytes(body)))
    return bytes(body)


def load(data, stores):
    entries = decode(data)
    for entry in entries:
        if entry.db >= len(stores):
            raise RdbError("database index %d is out of range" % entry.db)
    for store in stores:
        store.clear()
    for entry in entries:
        stores[entry.db].set(entry.key, entry.value, entry.expires_at)
    return len(entries)
