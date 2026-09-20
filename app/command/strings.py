from app import errors
from app.command.registry import command
from app.errors import RedisError
from app.resp.response import NULL_BULK, OK, array, bulk, integer
from app.util import INT64_MAX, INT64_MIN, format_float, now_ms, parse_float, parse_int


@command("get", 2)
def get(ctx, args):
    return bulk(ctx.db.read(args[0], bytes))


@command("set", -3, write=True)
def set_(ctx, args):
    key, value = args[0], args[1]
    if len(args) > 2:
        raise RedisError(errors.SYNTAX)
    ctx.store.set(key, value)
    return OK
