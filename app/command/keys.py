from app import errors
from app.command.registry import command
from app.errors import RedisError
from app.resp.response import NULL_BULK, OK, RespBuilder, array, bulk, integer, simple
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
        return 1
    entry.expires_at = when
    ctx.store.touch(key)
    return 1


def _expire(ctx, args, unit, absolute):
    amount = parse_int(args[1])
    flags = {flag.upper() for flag in args[2:]}
    if not flags <= _EXPIRE_FLAGS:
        raise RedisError("ERR Unsupported option %s" % args[2].decode("utf-8", "replace"))
    if b"NX" in flags and len(flags) > 1:
        raise RedisError("ERR NX and XX, GT or LT options at the same time are not compatible")
    when = amount * unit + (0 if absolute else now_ms())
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
