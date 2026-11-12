from app.command.registry import command
from app.persistence import rdb


@command("replconf", -1)
def replconf(ctx, args):
    return ctx.deps.repl.handle_replconf(ctx.client, args)


@command("psync", 3)
def psync(ctx, args):
    return ctx.deps.repl.handle_psync(ctx.client, rdb.encode(ctx.store))
