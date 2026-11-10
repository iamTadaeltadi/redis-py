import math

from app import errors
from app.command.registry import command
from app.errors import RedisError
from app.resp.response import NULL_BULK, OK, array, bulk, integer
from app.util import INT64_MAX, INT64_MIN, format_float, now_ms, parse_float, parse_int
from app.util import normalize_range

MAX_STRING_SIZE = 512 * 1024 * 1024

_EXPIRY_UNITS = {
    b"EX": (1000, False),
    b"PX": (1, False),
    b"EXAT": (1000, True),
    b"PXAT": (1, True),
}


class SetOptions:
    def __init__(self):
        self.expires_at = None
        self.nx = False
        self.xx = False
        self.keep_ttl = False
        self.get = False


def _expiry(option, raw, name):
    amount = parse_int(raw)
    if amount <= 0:
        raise RedisError("ERR invalid expire time in '%s' command" % name)
    unit, absolute = _EXPIRY_UNITS[option]
    return amount * unit + (0 if absolute else now_ms())


def _parse_set_options(args):
    options = SetOptions()
    index = 0
    while index < len(args):
        name = args[index].upper()
        if name in _EXPIRY_UNITS:
            if index + 1 >= len(args) or options.expires_at is not None:
                raise RedisError(errors.SYNTAX)
            options.expires_at = _expiry(name, args[index + 1], "set")
            index += 2
            continue
        if name == b"NX":
            options.nx = True
        elif name == b"XX":
            options.xx = True
        elif name == b"KEEPTTL":
            options.keep_ttl = True
        elif name == b"GET":
            options.get = True
        else:
            raise RedisError(errors.SYNTAX)
        index += 1
    if (options.nx and options.xx) or (options.keep_ttl and options.expires_at is not None):
        raise RedisError(errors.SYNTAX)
    return options


def _absolute_set(key, value, expires_at):
    rewritten = [b"SET", key, value]
    if expires_at is not None:
        rewritten += [b"PXAT", b"%d" % expires_at]
    return rewritten


@command("get", 2)
def get(ctx, args):
    return bulk(ctx.db.read(args[0], bytes))


@command("set", -3, write=True)
def set_(ctx, args):
    key, value = args[0], args[1]
    options = _parse_set_options(args[2:])
    old = ctx.db.read(key, bytes) if options.get else None
    entry = ctx.store.get(key)
    if (options.nx and entry is not None) or (options.xx and entry is None):
        ctx.rewrite()
        return bulk(old) if options.get else NULL_BULK
    expires_at = options.expires_at
    if options.keep_ttl and entry is not None:
        expires_at = entry.expires_at
    ctx.store.set(key, value, expires_at)
    ctx.rewrite(_absolute_set(key, value, expires_at))
    return bulk(old) if options.get else OK


def _increment(ctx, key, delta):
    current = ctx.db.read(key, bytes)
    value = (0 if current is None else parse_int(current)) + delta
    if not INT64_MIN <= value <= INT64_MAX:
        raise RedisError(errors.OVERFLOW)
    ctx.store.update(key, b"%d" % value)
    return integer(value)


@command("incr", 2, write=True)
def incr(ctx, args):
    return _increment(ctx, args[0], 1)


@command("decr", 2, write=True)
def decr(ctx, args):
    return _increment(ctx, args[0], -1)


@command("incrby", 3, write=True)
def incrby(ctx, args):
    return _increment(ctx, args[0], parse_int(args[1]))


@command("decrby", 3, write=True)
def decrby(ctx, args):
    return _increment(ctx, args[0], -parse_int(args[1]))


@command("incrbyfloat", 3, write=True)
def incrbyfloat(ctx, args):
    current = ctx.db.read(args[0], bytes)
    value = (0.0 if current is None else parse_float(current)) + parse_float(args[1])
    if math.isnan(value) or math.isinf(value):
        raise RedisError("ERR increment would produce NaN or Infinity")
    encoded = format_float(value)
    ctx.store.update(args[0], encoded)
    ctx.rewrite([b"SET", args[0], encoded, b"KEEPTTL"])
    return bulk(encoded)


@command("append", 3, write=True)
def append(ctx, args):
    value = (ctx.db.read(args[0], bytes) or b"") + args[1]
    ctx.store.update(args[0], value)
    return integer(len(value))


@command("strlen", 2)
def strlen(ctx, args):
    return integer(len(ctx.db.read(args[0], bytes) or b""))


@command("mget", -2)
def mget(ctx, args):
    values = []
    for key in args:
        entry = ctx.store.get(key)
        found = entry is not None and isinstance(entry.value, bytes)
        values.append(entry.value if found else None)
    return array(values)


@command("mset", -3, write=True)
def mset(ctx, args):
    if len(args) % 2:
        raise errors.wrong_args("mset")
    for index in range(0, len(args), 2):
        ctx.store.set(args[index], args[index + 1])
    return OK


@command("msetnx", -3, write=True)
def msetnx(ctx, args):
    if len(args) % 2:
        raise errors.wrong_args("msetnx")
    if any(ctx.store.get(args[index]) is not None for index in range(0, len(args), 2)):
        return integer(0)
    for index in range(0, len(args), 2):
        ctx.store.set(args[index], args[index + 1])
    return integer(1)


@command("setnx", 3, write=True)
def setnx(ctx, args):
    if ctx.store.get(args[0]) is not None:
        return integer(0)
    ctx.store.set(args[0], args[1])
    return integer(1)


def _set_with_ttl(ctx, args, unit, name):
    ttl = parse_int(args[1])
    if ttl <= 0:
        raise RedisError("ERR invalid expire time in '%s' command" % name)
    expires_at = now_ms() + ttl * unit
    ctx.store.set(args[0], args[2], expires_at)
    ctx.rewrite(_absolute_set(args[0], args[2], expires_at))
    return OK


@command("setex", 4, write=True)
def setex(ctx, args):
    return _set_with_ttl(ctx, args, 1000, "setex")


@command("psetex", 4, write=True)
def psetex(ctx, args):
    return _set_with_ttl(ctx, args, 1, "psetex")


@command("getset", 3, write=True)
def getset(ctx, args):
    old = ctx.db.read(args[0], bytes)
    ctx.store.set(args[0], args[1])
    return bulk(old)


@command("getdel", 2, write=True)
def getdel(ctx, args):
    old = ctx.db.read(args[0], bytes)
    if old is not None:
        ctx.store.delete(args[0])
    return bulk(old)


@command("getex", -2, write=True)
def getex(ctx, args):
    key = args[0]
    value = ctx.db.read(key, bytes)
    option = args[1].upper() if len(args) > 1 else None
    persist = False
    expires_at = None
    if len(args) == 2 and option == b"PERSIST":
        persist = True
    elif len(args) == 3 and option in _EXPIRY_UNITS:
        expires_at = _expiry(option, args[2], "getex")
    elif len(args) != 1:
        raise RedisError(errors.SYNTAX)
    ctx.rewrite()
    if value is None:
        return NULL_BULK
    entry = ctx.store.get(key)
    if persist:
        entry.expires_at = None
        ctx.rewrite([b"PERSIST", key])
    elif expires_at is not None:
        entry.expires_at = expires_at
        ctx.rewrite([b"PEXPIREAT", key, b"%d" % expires_at])
    return bulk(value)


@command("getrange", 4)
def getrange(ctx, args):
    value = ctx.db.read(args[0], bytes) or b""
    bounds = normalize_range(parse_int(args[1]), parse_int(args[2]), len(value))
    if bounds is None:
        return bulk(b"")
    return bulk(value[bounds[0]:bounds[1] + 1])


command("substr", 4)(getrange)


@command("setrange", 4, write=True)
def setrange(ctx, args):
    offset = parse_int(args[1])
    if offset < 0:
        raise RedisError("ERR offset is out of range")
    current = ctx.db.read(args[0], bytes) or b""
    patch = args[2]
    if not patch:
        return integer(len(current))
    if offset + len(patch) > MAX_STRING_SIZE:
        raise RedisError("ERR string exceeds maximum allowed size (proto-max-bulk-len)")
    padded = current.ljust(offset, b"\x00")
    updated = padded[:offset] + patch + padded[offset + len(patch):]
    ctx.store.update(args[0], updated)
    return integer(len(updated))
