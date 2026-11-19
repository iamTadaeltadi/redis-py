import random

from app import errors
from app.command.connection import database_index
from app.command.registry import command
from app.errors import RedisError
from app.glob import glob_match
from app.resp.response import NULL_BULK, OK, RespBuilder, array, bulk, integer, simple
from app.store import copy_value
from app.store import type_name
from app.util import now_ms, parse_int


@command("del", -2, write=True)
def delete(ctx, args):
    return integer(sum(1 for key in args if ctx.store.delete(key)))


@command("exists", -2)
def exists(ctx, args):
    return integer(sum(1 for key in args if ctx.store.get(key) is not None))


@command("type", 2)
def type_(ctx, args):
    entry = ctx.store.get(args[0])
    return simple("none" if entry is None else type_name(entry.value))

SAME_OBJECT = "ERR source and destination objects are the same"
_EXPIRE_FLAGS = frozenset([b"NX", b"XX", b"GT", b"LT"])


def _apply_expiry(ctx, key, when, flags):
    entry = ctx.store.get(key)
    if entry is None:
        return 0
    current = entry.expires_at
    if b"NX" in flags and current is not None:
        return 0
    if b"XX" in flags and current is None:
        return 0
    if b"GT" in flags and (current is None or when <= current):
        return 0
    if b"LT" in flags and current is not None and when >= current:
        return 0
    if when <= now_ms():
        ctx.store.delete(key)
        ctx.rewrite([b"DEL", key])
        return 1
    entry.expires_at = when
    ctx.store.touch(key)
    ctx.rewrite([b"PEXPIREAT", key, b"%d" % when])
    return 1


def _expire(ctx, args, unit, absolute):
    amount = parse_int(args[1])
    flags = {flag.upper() for flag in args[2:]}
    if not flags <= _EXPIRE_FLAGS:
        raise RedisError("ERR Unsupported option %s" % args[2].decode("utf-8", "replace"))
    if b"NX" in flags and len(flags) > 1:
        raise RedisError("ERR NX and XX, GT or LT options at the same time are not compatible")
    when = amount * unit + (0 if absolute else now_ms())
    ctx.rewrite()
    return integer(_apply_expiry(ctx, args[0], when, flags))


@command("expire", -3, write=True)
def expire(ctx, args):
    return _expire(ctx, args, 1000, False)


@command("pexpire", -3, write=True)
def pexpire(ctx, args):
    return _expire(ctx, args, 1, False)


def _remaining(ctx, key, unit):
    entry = ctx.store.get(key)
    if entry is None:
        return -2
    if entry.expires_at is None:
        return -1
    remaining = max(entry.expires_at - now_ms(), 0)
    return (remaining + unit // 2) // unit


@command("ttl", 2)
def ttl(ctx, args):
    return integer(_remaining(ctx, args[0], 1000))


@command("pttl", 2)
def pttl(ctx, args):
    return integer(_remaining(ctx, args[0], 1))


@command("expireat", -3, write=True)
def expireat(ctx, args):
    return _expire(ctx, args, 1000, True)


@command("pexpireat", -3, write=True)
def pexpireat(ctx, args):
    return _expire(ctx, args, 1, True)


@command("persist", 2, write=True)
def persist(ctx, args):
    entry = ctx.store.get(args[0])
    if entry is None or entry.expires_at is None:
        return integer(0)
    entry.expires_at = None
    ctx.store.touch(args[0])
    return integer(1)


def _expire_time(ctx, key, unit):
    entry = ctx.store.get(key)
    if entry is None:
        return -2
    if entry.expires_at is None:
        return -1
    return entry.expires_at // unit


@command("expiretime", 2)
def expiretime(ctx, args):
    return integer(_expire_time(ctx, args[0], 1000))


@command("pexpiretime", 2)
def pexpiretime(ctx, args):
    return integer(_expire_time(ctx, args[0], 1))


@command("keys", 2)
def keys(ctx, args):
    return array([key for key in ctx.store.keys() if glob_match(args[0], key)])


@command("scan", -2)
def scan(ctx, args):
    cursor = parse_int(args[0], "ERR invalid cursor")
    pattern = None
    wanted_type = None
    count = 10
    index = 1
    while index < len(args):
        option = args[index].upper()
        if index + 1 >= len(args):
            raise RedisError(errors.SYNTAX)
        if option == b"MATCH":
            pattern = args[index + 1]
        elif option == b"COUNT":
            count = parse_int(args[index + 1])
            if count < 1:
                raise RedisError(errors.SYNTAX)
        elif option == b"TYPE":
            wanted_type = args[index + 1].lower().decode("utf-8", "replace")
        else:
            raise RedisError(errors.SYNTAX)
        index += 2
    names = sorted(ctx.store.keys())
    page = names[cursor:cursor + count]
    next_cursor = cursor + count if cursor + count < len(names) else 0
    if pattern is not None:
        page = [key for key in page if glob_match(pattern, key)]
    if wanted_type is not None:
        page = [key for key in page if type_name(ctx.store.get(key).value) == wanted_type]
    builder = RespBuilder().array(2).bulk_string(b"%d" % next_cursor)
    return builder.array_bulk_strings(page).build()


def _rename(ctx, source, target):
    entry = ctx.store.get(source)
    if entry is None:
        raise RedisError(errors.NO_SUCH_KEY)
    if source != target:
        ctx.store.delete(source)
        ctx.store.set(target, entry.value, entry.expires_at)


@command("rename", 3, write=True)
def rename(ctx, args):
    _rename(ctx, args[0], args[1])
    return OK


@command("renamenx", 3, write=True)
def renamenx(ctx, args):
    if ctx.store.get(args[0]) is None:
        raise RedisError(errors.NO_SUCH_KEY)
    if ctx.store.get(args[1]) is not None:
        return integer(0)
    _rename(ctx, args[0], args[1])
    return integer(1)


@command("dbsize", 1)
def dbsize(ctx, args):
    return integer(len(ctx.store.keys()))


@command("randomkey", 1)
def randomkey(ctx, args):
    names = ctx.store.keys()
    if not names:
        return NULL_BULK
    return bulk(random.choice(names))


@command("flushdb", -1, write=True)
def flushdb(ctx, args):
    ctx.store.clear()
    return OK


@command("flushall", -1, write=True)
def flushall(ctx, args):
    for store in ctx.deps.stores:
        store.clear()
    return OK


@command("copy", -3, write=True)
def copy(ctx, args):
    replace = False
    target = ctx.store
    index = 2
    while index < len(args):
        option = args[index].upper()
        if option == b"REPLACE":
            replace = True
            index += 1
        elif option == b"DB" and index + 1 < len(args):
            target = ctx.deps.stores[database_index(ctx, args[index + 1])]
            index += 2
        else:
            raise RedisError(errors.SYNTAX)
    if target is ctx.store and args[0] == args[1]:
        raise RedisError(SAME_OBJECT)
    entry = ctx.store.get(args[0])
    if entry is None:
        return integer(0)
    if target.get(args[1]) is not None and not replace:
        return integer(0)
    target.set(args[1], copy_value(entry.value), entry.expires_at)
    target.notify(args[1])
    return integer(1)


@command("move", 3, write=True)
def move(ctx, args):
    target = ctx.deps.stores[database_index(ctx, args[1])]
    if target is ctx.store:
        raise RedisError(SAME_OBJECT)
    entry = ctx.store.get(args[0])
    if entry is None or target.get(args[0]) is not None:
        return integer(0)
    ctx.store.delete(args[0])
    target.set(args[0], entry.value, entry.expires_at)
    target.notify(args[0])
    return integer(1)


def _swap_index(ctx, raw, position):
    index = parse_int(raw, "ERR invalid %s DB index" % position)
    if not 0 <= index < len(ctx.deps.stores):
        raise RedisError("ERR DB index is out of range")
    return index


@command("swapdb", 3, write=True)
def swapdb(ctx, args):
    first = _swap_index(ctx, args[0], "first")
    second = _swap_index(ctx, args[1], "second")
    if first != second:
        ctx.deps.stores[first].swap(ctx.deps.stores[second])
    return OK


@command("touch", -2)
def touch(ctx, args):
    return integer(sum(1 for key in args if ctx.store.get(key) is not None))


command("unlink", -2, write=True)(delete)
