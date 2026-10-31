from app import errors
from app.command.registry import command
from app.errors import RedisError
from app.resp.response import OK


def _text(raw):
    return raw.decode("utf-8", "replace")


@command("auth", -2)
def auth(ctx, args):
    if len(args) > 2:
        raise errors.wrong_args("auth")
    username = "default" if len(args) == 1 else _text(args[0])
    user = ctx.deps.acl.authenticate(username, args[-1])
    if user is None:
        raise RedisError(errors.WRONG_PASS)
    ctx.client.user = user
    return OK
