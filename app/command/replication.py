from app import errors
from app.command.registry import command
from app.errors import RedisError
from app.persistence import rdb
from app.propagation import rewind_selection
from app.resp.response import integer
from app.util import parse_int


@command("replconf", -1)
def replconf(ctx, args):
    return ctx.deps.repl.handle_replconf(ctx.client, args)


@command("psync", 3)
def psync(ctx, args):
    if ctx.deps.config.is_master:
        rewind_selection(ctx.deps)
    return ctx.deps.repl.handle_psync(ctx.client, rdb.encode(ctx.deps.stores))


@command("wait", 3)
async def wait(ctx, args):
    required = parse_int(args[0])
    timeout = parse_int(args[1], "ERR timeout is not an integer or out of range")
    if required < 0:
        raise RedisError(errors.NOT_INTEGER)
    if timeout < 0:
        raise RedisError(errors.NEGATIVE_TIMEOUT)
    return integer(await ctx.deps.repl.wait(ctx.client, required, timeout))
