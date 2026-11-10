import time

from app import errors
from app.command.registry import command
from app.errors import RedisError
from app.resp.response import EMPTY_ARRAY, NULL_ARRAY, NULL_BULK, OK, array, bulk, integer
from app.store import List
from app.util import normalize_range, parse_float, parse_int


def _push(ctx, args, left, create=True):
    key = args[0]
    values = ctx.db.edit(key, List, create=create)
    if values is None:
        return integer(0)
    if left:
        values.lpush(*args[1:])
    else:
        values.rpush(*args[1:])
    ctx.store.notify(key, len(args) - 1)
    return integer(len(values))


@command("rpush", -3, write=True)
def rpush(ctx, args):
    return _push(ctx, args, left=False)


@command("lpush", -3, write=True)
def lpush(ctx, args):
    return _push(ctx, args, left=True)


@command("lrange", 4)
def lrange(ctx, args):
    start, end = parse_int(args[1]), parse_int(args[2])
    values = ctx.db.read(args[0], List)
    if values is None:
        return EMPTY_ARRAY
    bounds = normalize_range(start, end, len(values))
    if bounds is None:
        return EMPTY_ARRAY
    return array(values.lrange(*bounds))


@command("llen", 2)
def llen(ctx, args):
    values = ctx.db.read(args[0], List)
    return integer(0 if values is None else len(values))


def _pop(ctx, args, left, name):
    if len(args) > 2:
        raise errors.wrong_args(name)
    count = None
    if len(args) == 2:
        count = parse_int(args[1], errors.NEGATIVE_COUNT)
        if count < 0:
            raise RedisError(errors.NEGATIVE_COUNT)
    values = ctx.db.edit(args[0], List)
    if values is None:
        return NULL_BULK if count is None else NULL_ARRAY
    amount = 1 if count is None else count
    popped = values.lpop(amount) if left else values.rpop(amount)
    ctx.db.prune(args[0])
    if count is None:
        return bulk(popped[0])
    return array(popped)


@command("lpop", -2, write=True)
def lpop(ctx, args):
    return _pop(ctx, args, True, "lpop")


@command("rpop", -2, write=True)
def rpop(ctx, args):
    return _pop(ctx, args, False, "rpop")


async def _blocking_pop(ctx, args, left):
    keys = args[:-1]
    timeout = parse_float(args[-1], errors.TIMEOUT_NOT_FLOAT)
    if timeout < 0:
        raise RedisError(errors.NEGATIVE_TIMEOUT)
    deadline = None if timeout == 0 else time.monotonic() + timeout
    while True:
        for key in keys:
            values = ctx.db.edit(key, List)
            if values is None:
                continue
            value = (values.lpop() if left else values.rpop())[0]
            ctx.db.prune(key)
            ctx.rewrite([b"LPOP" if left else b"RPOP", key])
            return array([key, value])
        ctx.rewrite()
        if not ctx.can_block:
            return NULL_ARRAY
        remaining = None if deadline is None else deadline - time.monotonic()
        if remaining is not None and remaining <= 0:
            return NULL_ARRAY
        if not await ctx.block(keys, remaining):
            return NULL_ARRAY


@command("blpop", -3, write=True)
async def blpop(ctx, args):
    return await _blocking_pop(ctx, args, True)


@command("brpop", -3, write=True)
async def brpop(ctx, args):
    return await _blocking_pop(ctx, args, False)


@command("lindex", 3)
def lindex(ctx, args):
    index = parse_int(args[1])
    values = ctx.db.read(args[0], List)
    return bulk(None if values is None else values.index(index))


@command("lset", 4, write=True)
def lset(ctx, args):
    index = parse_int(args[1])
    values = ctx.db.edit(args[0], List)
    if values is None:
        raise RedisError(errors.NO_SUCH_KEY)
    if not values.set(index, args[2]):
        raise RedisError(errors.INDEX_OUT_OF_RANGE)
    return OK


@command("lrem", 4, write=True)
def lrem(ctx, args):
    count = parse_int(args[1])
    values = ctx.db.edit(args[0], List)
    if values is None:
        return integer(0)
    removed = values.remove(count, args[2])
    ctx.db.prune(args[0])
    return integer(removed)


@command("ltrim", 4, write=True)
def ltrim(ctx, args):
    start, end = parse_int(args[1]), parse_int(args[2])
    values = ctx.db.edit(args[0], List)
    if values is None:
        return OK
    bounds = normalize_range(start, end, len(values))
    if bounds is None:
        ctx.store.delete(args[0])
    else:
        values.trim(*bounds)
    return OK


@command("linsert", 5, write=True)
def linsert(ctx, args):
    where = args[1].upper()
    if where not in (b"BEFORE", b"AFTER"):
        raise RedisError(errors.SYNTAX)
    values = ctx.db.edit(args[0], List)
    if values is None:
        return integer(0)
    return integer(values.insert(args[2], args[3], where == b"BEFORE"))


@command("lpushx", -3, write=True)
def lpushx(ctx, args):
    return _push(ctx, args, left=True, create=False)


@command("rpushx", -3, write=True)
def rpushx(ctx, args):
    return _push(ctx, args, left=False, create=False)


def _move(ctx, source, target, from_left, to_left):
    values = ctx.db.read(source, List)
    if values is None:
        return NULL_BULK
    destination = values if source == target else ctx.db.edit(target, List, create=True)
    ctx.store.touch(source)
    value = (values.lpop() if from_left else values.rpop())[0]
    if to_left:
        destination.lpush(value)
    else:
        destination.rpush(value)
    ctx.db.prune(source)
    ctx.store.notify(target, 1)
    return bulk(value)


def _side(raw):
    side = raw.upper()
    if side not in (b"LEFT", b"RIGHT"):
        raise RedisError(errors.SYNTAX)
    return side == b"LEFT"


@command("lmove", 5, write=True)
def lmove(ctx, args):
    return _move(ctx, args[0], args[1], _side(args[2]), _side(args[3]))


@command("rpoplpush", 3, write=True)
def rpoplpush(ctx, args):
    return _move(ctx, args[0], args[1], False, True)
