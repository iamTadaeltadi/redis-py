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
