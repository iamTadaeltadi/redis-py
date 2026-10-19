import functools
import operator

from app import errors
from app.command.registry import command
from app.errors import RedisError
from app.resp.response import integer
from app.util import normalize_range, parse_int

MAX_BIT_OFFSET = 2**32

BIT_OFFSET_ERROR = "ERR bit offset is not an integer or out of range"


def _bit_offset(raw):
    offset = parse_int(raw, BIT_OFFSET_ERROR)
    if not 0 <= offset < MAX_BIT_OFFSET:
        raise RedisError(BIT_OFFSET_ERROR)
    return offset


@command("setbit", 4, write=True)
def setbit(ctx, args):
    offset = _bit_offset(args[1])
    if args[2] not in (b"0", b"1"):
        raise RedisError("ERR bit is not an integer or out of range")
    data = bytearray(ctx.db.read(args[0], bytes) or b"")
    index = offset >> 3
    mask = 0x80 >> (offset & 7)
    if index >= len(data):
        data.extend(bytes(index - len(data) + 1))
    previous = 1 if data[index] & mask else 0
    if args[2] == b"1":
        data[index] |= mask
    else:
        data[index] &= ~mask & 0xFF
    ctx.store.update(args[0], bytes(data))
    return integer(previous)


@command("getbit", 3)
def getbit(ctx, args):
    offset = _bit_offset(args[1])
    data = ctx.db.read(args[0], bytes) or b""
    index = offset >> 3
    if index >= len(data):
        return integer(0)
    return integer((data[index] >> (7 - (offset & 7))) & 1)


def _popcount(data):
    return int.from_bytes(data, "big").bit_count()


@command("bitcount", -2)
def bitcount(ctx, args):
    data = ctx.db.read(args[0], bytes) or b""
    if len(args) == 1:
        return integer(_popcount(data))
    if len(args) not in (3, 4):
        raise RedisError(errors.SYNTAX)
    start, end = parse_int(args[1]), parse_int(args[2])
    by_bit = False
    if len(args) == 4:
        unit = args[3].upper()
        if unit not in (b"BYTE", b"BIT"):
            raise RedisError(errors.SYNTAX)
        by_bit = unit == b"BIT"
    total = len(data) * 8 if by_bit else len(data)
    bounds = normalize_range(start, end, total)
    if bounds is None:
        return integer(0)
    if not by_bit:
        return integer(_popcount(data[bounds[0]:bounds[1] + 1]))
    width = bounds[1] - bounds[0] + 1
    window = int.from_bytes(data, "big") >> (total - 1 - bounds[1])
    return integer((window & ((1 << width) - 1)).bit_count())

_BIT_OPERATORS = {b"AND": operator.and_, b"OR": operator.or_, b"XOR": operator.xor}


@command("bitop", -4, write=True)
def bitop(ctx, args):
    operation = args[0].upper()
    sources = [ctx.db.read(key, bytes) or b"" for key in args[2:]]
    if operation == b"NOT":
        if len(sources) != 1:
            raise RedisError("ERR BITOP NOT must be called with a single source key.")
        result = bytes(~byte & 0xFF for byte in sources[0])
    elif operation in _BIT_OPERATORS:
        size = max(len(source) for source in sources)
        numbers = [int.from_bytes(source.ljust(size, b"\x00"), "big") for source in sources]
        result = functools.reduce(_BIT_OPERATORS[operation], numbers).to_bytes(size, "big")
    else:
        raise RedisError(errors.SYNTAX)
    if result:
        ctx.store.set(args[1], result)
    else:
        ctx.store.delete(args[1])
    return integer(len(result))


@command("bitpos", -3)
def bitpos(ctx, args):
    if args[1] not in (b"0", b"1"):
        raise RedisError("ERR The bit argument must be 1 or 0.")
    if len(args) > 4:
        raise RedisError(errors.SYNTAX)
    bit = int(args[1])
    data = ctx.db.read(args[0], bytes) or b""
    if not data:
        return integer(-1 if bit else 0)
    start = parse_int(args[2]) if len(args) > 2 else 0
    end = parse_int(args[3]) if len(args) > 3 else -1
    bounds = normalize_range(start, end, len(data))
    if bounds is None:
        return integer(-1)
    skip = 0x00 if bit else 0xFF
    for index in range(bounds[0], bounds[1] + 1):
        byte = data[index]
        if byte == skip:
            continue
        for shift in range(8):
            if (byte >> (7 - shift)) & 1 == bit:
                return integer(index * 8 + shift)
    if bit == 0 and len(args) < 4:
        return integer(len(data) * 8)
    return integer(-1)
