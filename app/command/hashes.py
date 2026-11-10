import math

from app import errors
from app.command.registry import command
from app.errors import RedisError
from app.resp.response import OK, array, bulk, integer
from app.util import INT64_MAX, INT64_MIN, format_float, parse_float, parse_int

NOT_HASH_INTEGER = "ERR hash value is not an integer"
NOT_HASH_FLOAT = "ERR hash value is not a float"


def _store_fields(ctx, name, args):
    if len(args) % 2 == 0:
        raise errors.wrong_args(name)
    fields = ctx.db.edit(args[0], dict, create=True)
    added = 0
    for index in range(1, len(args), 2):
        if args[index] not in fields:
            added += 1
        fields[args[index]] = args[index + 1]
    return added


@command("hset", -4, write=True)
def hset(ctx, args):
    return integer(_store_fields(ctx, "hset", args))


@command("hget", 3)
def hget(ctx, args):
    fields = ctx.db.read(args[0], dict) or {}
    return bulk(fields.get(args[1]))


@command("hgetall", 2)
def hgetall(ctx, args):
    fields = ctx.db.read(args[0], dict) or {}
    return array([item for pair in fields.items() for item in pair])


@command("hdel", -3, write=True)
def hdel(ctx, args):
    fields = ctx.db.edit(args[0], dict)
    if fields is None:
        return integer(0)
    removed = sum(1 for field in args[1:] if fields.pop(field, None) is not None)
    ctx.db.prune(args[0])
    return integer(removed)


@command("hexists", 3)
def hexists(ctx, args):
    fields = ctx.db.read(args[0], dict) or {}
    return integer(1 if args[1] in fields else 0)


@command("hlen", 2)
def hlen(ctx, args):
    return integer(len(ctx.db.read(args[0], dict) or {}))


@command("hkeys", 2)
def hkeys(ctx, args):
    return array(list(ctx.db.read(args[0], dict) or {}))


@command("hvals", 2)
def hvals(ctx, args):
    return array(list((ctx.db.read(args[0], dict) or {}).values()))


@command("hmget", -3)
def hmget(ctx, args):
    fields = ctx.db.read(args[0], dict) or {}
    return array([fields.get(field) for field in args[1:]])


@command("hmset", -4, write=True)
def hmset(ctx, args):
    _store_fields(ctx, "hmset", args)
    return OK


@command("hincrby", 4, write=True)
def hincrby(ctx, args):
    delta = parse_int(args[2])
    current = (ctx.db.read(args[0], dict) or {}).get(args[1], b"0")
    value = parse_int(current, NOT_HASH_INTEGER) + delta
    if not INT64_MIN <= value <= INT64_MAX:
        raise RedisError(errors.OVERFLOW)
    ctx.db.edit(args[0], dict, create=True)[args[1]] = b"%d" % value
    return integer(value)


@command("hincrbyfloat", 4, write=True)
def hincrbyfloat(ctx, args):
    delta = parse_float(args[2])
    current = (ctx.db.read(args[0], dict) or {}).get(args[1], b"0")
    value = parse_float(current, NOT_HASH_FLOAT) + delta
    if math.isnan(value) or math.isinf(value):
        raise RedisError("ERR increment would produce NaN or Infinity")
    encoded = format_float(value)
    ctx.db.edit(args[0], dict, create=True)[args[1]] = encoded
    ctx.rewrite([b"HSET", args[0], args[1], encoded])
    return bulk(encoded)


@command("hsetnx", 4, write=True)
def hsetnx(ctx, args):
    if args[1] in (ctx.db.read(args[0], dict) or {}):
        return integer(0)
    ctx.db.edit(args[0], dict, create=True)[args[1]] = args[2]
    return integer(1)


@command("hstrlen", 3)
def hstrlen(ctx, args):
    fields = ctx.db.read(args[0], dict) or {}
    return integer(len(fields.get(args[1], b"")))
