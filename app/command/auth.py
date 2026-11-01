from app import errors
from app.command.registry import command
from app.errors import RedisError
from app.resp.response import OK
from app.resp.response import NULL_ARRAY, RespBuilder, bulk
from app.resp.response import array, integer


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

_IGNORED_RULES = ("~", "%", "&", "+", "-", "allkeys", "allcommands", "allchannels", "resetkeys")


def _apply_rule(user, rule):
    if rule == "on":
        user.enable()
    elif rule == "off":
        user.disable()
    elif rule == "nopass":
        user.allow_any_password()
    elif rule == "resetpass":
        user.reset_passwords()
    elif rule.startswith(">") and len(rule) > 1:
        user.set_password(rule[1:])
    elif rule.startswith("<") and len(rule) > 1:
        user.remove_password(rule[1:])
    elif not rule.startswith(_IGNORED_RULES):
        raise RedisError("ERR Error in ACL SETUSER modifier '%s': Syntax error" % rule)


def _set_user(ctx, args):
    if len(args) < 2:
        raise errors.wrong_args("acl|setuser")
    user = ctx.deps.acl.get_or_create_user(_text(args[1]))
    for rule in args[2:]:
        _apply_rule(user, _text(rule))
    return OK


def _get_user(ctx, args):
    if len(args) != 2:
        raise errors.wrong_args("acl|getuser")
    user = ctx.deps.acl.find_user(_text(args[1]))
    if user is None:
        return NULL_ARRAY
    builder = RespBuilder().array(4)
    builder.bulk_string(b"flags").array_bulk_strings(user.flags)
    builder.bulk_string(b"passwords").array_bulk_strings(user.passwords)
    return builder.build()


def _describe(user):
    parts = ["user", user.username] + user.flags
    parts += ["#" + password for password in user.passwords]
    return " ".join(parts + ["~*", "&*", "+@all"])


def _delete_users(ctx, args):
    if len(args) < 2:
        raise errors.wrong_args("acl|deluser")
    return integer(sum(1 for name in args[1:] if ctx.deps.acl.delete_user(_text(name))))


@command("acl", -2)
def acl(ctx, args):
    action = args[0].upper()
    if action == b"WHOAMI":
        user = ctx.client.user
        return bulk("default" if user is None else user.username)
    if action == b"SETUSER":
        return _set_user(ctx, args)
    if action == b"GETUSER":
        return _get_user(ctx, args)
    if action == b"USERS":
        return array(sorted(ctx.deps.acl.users))
    if action == b"LIST":
        users = ctx.deps.acl.users
        return array([_describe(users[name]) for name in sorted(users)])
    if action == b"DELUSER":
        return _delete_users(ctx, args)
    raise RedisError(
        "ERR unknown subcommand '%s'. Try ACL HELP." % args[0].decode("utf-8", "replace")
    )
