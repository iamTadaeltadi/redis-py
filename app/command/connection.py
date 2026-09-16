from app import errors
from app.command.registry import command
from app.errors import QuitSignal
from app.resp.response import PONG, bulk


@command("ping", -1)
def ping(ctx, args):
    if len(args) > 1:
        raise errors.wrong_args("ping")
    if args:
        return bulk(args[0])
    return PONG


@command("echo", 2)
def echo(ctx, args):
    return bulk(args[0])


@command("quit", -1)
def quit_(ctx, args):
    raise QuitSignal()
