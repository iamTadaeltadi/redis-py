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
