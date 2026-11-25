import struct

HEADER = struct.Struct("<IH")
END = 0xFF
MAX_COUNT = 0xFFFF
BACKLEN_LIMITS = (127, 16383, 2097151, 268435455)


class ListpackError(ValueError):
    pass


def _backlen_size(size):
    if size <= BACKLEN_LIMITS[0]:
        return 1
    for extra, limit in enumerate(BACKLEN_LIMITS[1:], 2):
        if size < limit:
            return extra
    return 5


def _backlen(size):
    width = _backlen_size(size)
    if width == 1:
        return bytes([size])
    encoded = [size >> (7 * (width - 1))]
    for shift in range(width - 2, -1, -1):
        encoded.append(((size >> (7 * shift)) & 127) | 128)
    return bytes(encoded)


def _encode_integer(value):
    if 0 <= value <= 127:
        return bytes([value])
    if -4096 <= value <= 4095:
        if value < 0:
            value += 1 << 13
        return bytes([0xC0 | (value >> 8), value & 0xFF])
    if -(1 << 15) <= value < 1 << 15:
        return b"\xF1" + struct.pack("<h", value)
    if -(1 << 23) <= value < 1 << 23:
        return b"\xF2" + (value & 0xFFFFFF).to_bytes(3, "little")
    if -(1 << 31) <= value < 1 << 31:
        return b"\xF3" + struct.pack("<i", value)
    if -(1 << 63) <= value < 1 << 63:
        return b"\xF4" + struct.pack("<q", value)
    raise ListpackError("integer does not fit in a listpack: %d" % value)


def _encode_string(data):
    size = len(data)
    if size < 64:
        return bytes([0x80 | size]) + data
    if size < 4096:
        return bytes([0xE0 | (size >> 8), size & 0xFF]) + data
    return b"\xF0" + struct.pack("<I", size) + data


def encode(elements):
    body = bytearray()
    for element in elements:
        if isinstance(element, int):
            entry = _encode_integer(element)
        else:
            entry = _encode_string(bytes(element))
        body += entry + _backlen(len(entry))
    total = HEADER.size + len(body) + 1
    return HEADER.pack(total, min(len(elements), MAX_COUNT)) + bytes(body) + bytes([END])


def _decode_entry(data, position):
    first = data[position]
    if first & 0x80 == 0:
        return first, 1
    if first & 0xC0 == 0x80:
        size = first & 0x3F
        return data[position + 1:position + 1 + size], 1 + size
    if first & 0xE0 == 0xC0:
        value = ((first & 0x1F) << 8) | data[position + 1]
        return (value - (1 << 13) if value >= 1 << 12 else value), 2
    if first & 0xF0 == 0xE0:
        size = ((first & 0x0F) << 8) | data[position + 1]
        return data[position + 2:position + 2 + size], 2 + size
    if first == 0xF0:
        size = struct.unpack_from("<I", data, position + 1)[0]
        return data[position + 5:position + 5 + size], 5 + size
    if first == 0xF1:
        return struct.unpack_from("<h", data, position + 1)[0], 3
    if first == 0xF2:
        return int.from_bytes(data[position + 1:position + 4], "little", signed=True), 4
    if first == 0xF3:
        return struct.unpack_from("<i", data, position + 1)[0], 5
    if first == 0xF4:
        return struct.unpack_from("<q", data, position + 1)[0], 9
    raise ListpackError("invalid listpack entry encoding: 0x%02X" % first)


def decode(data):
    if len(data) < HEADER.size + 1:
        raise ListpackError("listpack is too short")
    total, _ = HEADER.unpack_from(data)
    if total != len(data) or data[-1] != END:
        raise ListpackError("listpack length does not match its header")
    elements = []
    position = HEADER.size
    last = len(data) - 1
    try:
        while position < last:
            value, size = _decode_entry(data, position)
            position += size + _backlen_size(size)
            elements.append(value)
    except (IndexError, struct.error) as exc:
        raise ListpackError("truncated listpack entry") from exc
    if position != last:
        raise ListpackError("listpack entries overrun the buffer")
    return elements
