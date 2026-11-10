import random

from app import errors
from app.command.registry import command
from app.errors import RedisError
from app.resp.response import NULL_BULK, array, bulk, integer
from app.util import parse_int


@command("sadd", -3, write=True)
def sadd(ctx, args):
    members = ctx.db.edit(args[0], set, create=True)
    before = len(members)
    members.update(args[1:])
    return integer(len(members) - before)


@command("srem", -3, write=True)
def srem(ctx, args):
    members = ctx.db.edit(args[0], set)
    if members is None:
        return integer(0)
    before = len(members)
    members.difference_update(args[1:])
    ctx.db.prune(args[0])
    return integer(before - len(members))


@command("smembers", 2)
def smembers(ctx, args):
    return array(sorted(ctx.db.read(args[0], set) or ()))


@command("scard", 2)
def scard(ctx, args):
    return integer(len(ctx.db.read(args[0], set) or ()))


@command("sismember", 3)
def sismember(ctx, args):
    members = ctx.db.read(args[0], set) or ()
    return integer(1 if args[1] in members else 0)


@command("smismember", -3)
def smismember(ctx, args):
    members = ctx.db.read(args[0], set) or ()
    return b"*%d\r\n" % (len(args) - 1) + b"".join(
        integer(1 if member in members else 0) for member in args[1:]
    )


def _count_argument(args, name):
    if len(args) > 2:
        raise errors.wrong_args(name)
    if len(args) == 1:
        return None
    return parse_int(args[1])


@command("spop", -2, write=True)
def spop(ctx, args):
    count = _count_argument(args, "spop")
    if count is not None and count < 0:
        raise RedisError(errors.NEGATIVE_COUNT)
    members = ctx.db.edit(args[0], set)
    ctx.rewrite()
    if members is None:
        return NULL_BULK if count is None else array([])
    amount = 1 if count is None else min(count, len(members))
    chosen = random.sample(sorted(members), amount)
    members.difference_update(chosen)
    ctx.db.prune(args[0])
    if chosen:
        ctx.rewrite([b"SREM", args[0]] + chosen)
    if count is None:
        return bulk(chosen[0])
    return array(chosen)


@command("srandmember", -2)
def srandmember(ctx, args):
    count = _count_argument(args, "srandmember")
    members = sorted(ctx.db.read(args[0], set) or ())
    if count is None:
        return bulk(random.choice(members) if members else None)
    if not members:
        return array([])
    if count < 0:
        return array([random.choice(members) for _ in range(-count)])
    return array(random.sample(members, min(count, len(members))))


def _combine(ctx, keys, operation):
    groups = [ctx.db.read(key, set) or set() for key in keys]
    result = set(groups[0])
    for group in groups[1:]:
        if operation == "union":
            result |= group
        elif operation == "inter":
            result &= group
        else:
            result -= group
    return result


@command("sunion", -2)
def sunion(ctx, args):
    return array(sorted(_combine(ctx, args, "union")))


@command("sinter", -2)
def sinter(ctx, args):
    return array(sorted(_combine(ctx, args, "inter")))


@command("sdiff", -2)
def sdiff(ctx, args):
    return array(sorted(_combine(ctx, args, "diff")))


def _combine_into(ctx, args, operation):
    result = _combine(ctx, args[1:], operation)
    if result:
        ctx.store.set(args[0], result)
    else:
        ctx.store.delete(args[0])
    return integer(len(result))


@command("sunionstore", -3, write=True)
def sunionstore(ctx, args):
    return _combine_into(ctx, args, "union")


@command("sinterstore", -3, write=True)
def sinterstore(ctx, args):
    return _combine_into(ctx, args, "inter")


@command("sdiffstore", -3, write=True)
def sdiffstore(ctx, args):
    return _combine_into(ctx, args, "diff")


@command("smove", 4, write=True)
def smove(ctx, args):
    source = ctx.db.read(args[0], set)
    ctx.db.read(args[1], set)
    if source is None or args[2] not in source:
        return integer(0)
    ctx.db.edit(args[0], set).discard(args[2])
    ctx.db.edit(args[1], set, create=True).add(args[2])
    ctx.db.prune(args[0])
    return integer(1)
