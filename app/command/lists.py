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
    return integer(len(values))


@command("rpush", -3, write=True)
def rpush(ctx, args):
    return _push(ctx, args, left=False)


@command("lpush", -3, write=True)
def lpush(ctx, args):
    return _push(ctx, args, left=True)
