from app import errors
from app.command.registry import command
from app.errors import RedisError
from app.resp.response import NULL_BULK, OK, RespBuilder, array, bulk, integer, simple
from app.util import now_ms, parse_int


@command("del", -2, write=True)
def delete(ctx, args):
    return integer(sum(1 for key in args if ctx.store.delete(key)))


@command("exists", -2)
def exists(ctx, args):
    return integer(sum(1 for key in args if ctx.store.get(key) is not None))
