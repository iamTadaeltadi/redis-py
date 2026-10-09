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
