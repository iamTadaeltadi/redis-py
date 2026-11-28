import copy

from app import errors
from app.acl.user import KEY_ACCESS, User
from app.command.categories import CATEGORIES, commands_in
from app.command.permissions import denial
from app.command.registry import COMMANDS, command
from app.errors import RedisError
from app.resp.response import OK
from app.resp.response import NULL_ARRAY, RespBuilder, bulk
from app.resp.response import array, integer


MODIFIER_ERROR = "ERR Error in ACL SETUSER modifier '%s': %s"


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

SELECTOR_UNSUPPORTED = "selectors are not supported"
UNKNOWN_COMMAND = "Unknown command or category name in ACL"


def _command_target(raw):
    target = raw.lower()
    if target.startswith("@"):
        return target if target == "@all" or target[1:] in CATEGORIES else None
    base = target.partition("|")[0]
    return target if base.encode() in COMMANDS else None


def _apply_key_rule(user, rule):
    prefix, separator, pattern = rule.partition("~")
    access = KEY_ACCESS.get(prefix.upper())
    if not separator or access is None or not pattern:
        return False
    user.add_key_pattern(access, pattern.encode())
    return True


def _apply_rule(user, rule):
    lowered = rule.lower()
    if lowered == "on":
        user.enable()
    elif lowered == "off":
        user.disable()
    elif lowered == "nopass":
        user.allow_any_password()
    elif lowered == "resetpass":
        user.reset_passwords()
    elif lowered == "reset":
        user.reset()
    elif lowered == "allkeys":
        user.add_key_pattern("rw", b"*")
    elif lowered == "resetkeys":
        user.reset_keys()
    elif lowered == "allchannels":
        user.reset_channels()
        user.add_channel_pattern(b"*")
    elif lowered == "resetchannels":
        user.reset_channels()
    elif lowered in ("allcommands", "nocommands"):
        user.add_command_rule(lowered == "allcommands", "@all")
    elif rule.startswith(">") and len(rule) > 1:
        user.set_password(rule[1:])
    elif rule.startswith("<") and len(rule) > 1:
        user.remove_password(rule[1:])
    elif rule.startswith("&") and len(rule) > 1:
        user.add_channel_pattern(rule[1:].encode())
    elif rule[:1] in ("+", "-") and len(rule) > 1:
        target = _command_target(rule[1:])
        if target is None:
            raise RedisError(MODIFIER_ERROR % (rule, UNKNOWN_COMMAND))
        user.add_command_rule(rule[0] == "+", target)
    elif rule.startswith("("):
        raise RedisError(MODIFIER_ERROR % (rule, SELECTOR_UNSUPPORTED))
    elif not _apply_key_rule(user, rule):
        raise RedisError(MODIFIER_ERROR % (rule, "Syntax error"))


def _set_user(ctx, args):
    if len(args) < 2:
        raise errors.wrong_args("acl|setuser")
    name = _text(args[1])
    existing = ctx.deps.acl.find_user(name)
    draft = User(name) if existing is None else copy.deepcopy(existing)
    for rule in args[2:]:
        _apply_rule(draft, _text(rule))
    ctx.deps.acl.get_or_create_user(name).adopt(draft)
    return OK


def _get_user(ctx, args):
    if len(args) != 2:
        raise errors.wrong_args("acl|getuser")
    user = ctx.deps.acl.find_user(_text(args[1]))
    if user is None:
        return NULL_ARRAY
    builder = RespBuilder().array(12)
    builder.bulk_string(b"flags").array_bulk_strings(user.flags)
    builder.bulk_string(b"passwords").array_bulk_strings(user.passwords)
    builder.bulk_string(b"commands").bulk_string(user.describe_commands())
    builder.bulk_string(b"keys").bulk_string(user.describe_keys())
    builder.bulk_string(b"channels").bulk_string(user.describe_channels())
    builder.bulk_string(b"selectors").empty_array()
    return builder.build()


def _describe(user):
    parts = ["user", user.username] + user.flags
    parts += ["#" + password for password in user.passwords]
    parts += [user.describe_keys(), user.describe_channels(), user.describe_commands()]
    return " ".join(part for part in parts if part)


def _categories(args):
    if len(args) == 1:
        return array(CATEGORIES)
    category = _text(args[1]).lower()
    if len(args) != 2 or category not in CATEGORIES:
        raise RedisError("ERR Unknown category '%s'" % category)
    return array(commands_in(category))


def _dry_run(ctx, args):
    if len(args) < 3:
        raise errors.wrong_args("acl|dryrun")
    user = ctx.deps.acl.find_user(_text(args[1]))
    if user is None:
        raise RedisError("ERR User '%s' not found" % _text(args[1]))
    spec = COMMANDS.get(args[2].lower())
    if spec is None:
        raise RedisError("ERR Command '%s' not found" % _text(args[2]))
    if not spec.accepts(len(args) - 2):
        raise errors.wrong_args(_text(args[2]).lower())
    reason = denial(user, args[2:])
    return OK if reason is None else bulk(reason)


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
    if action == b"CAT":
        return _categories(args)
    if action == b"DRYRUN":
        return _dry_run(ctx, args)
    raise RedisError(
        "ERR unknown subcommand '%s'. Try ACL HELP." % args[0].decode("utf-8", "replace")
    )
