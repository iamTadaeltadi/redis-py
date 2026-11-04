import struct
from dataclasses import dataclass

from app.persistence import lzf
from app.persistence.crc64 import crc64
from app.store import List, SortedSet

MAGIC = b"REDIS"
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


class RdbError(Exception):
    pass


@dataclass
class RdbEntry:
    key: bytes
    value: object
    expires_at: int = None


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
    while True:
        opcode = reader.byte()
        if opcode == OPCODE_EOF:
            break
        if opcode == OPCODE_AUX:
            reader.string()
            reader.string()
        elif opcode == OPCODE_SELECT_DB:
            reader.size()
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
            entries.append(RdbEntry(key, _read_value(reader, opcode), expires_at))
            expires_at = None
    _verify_checksum(data, reader)
    return entries
