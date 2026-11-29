from app.command.categories import categories_of
from app.command.keyspec import keys_of

CONTAINERS = frozenset([b"acl", b"client", b"command", b"config", b"pubsub", b"xgroup", b"xinfo"])
NO_COMMAND = "User %s has no permissions to run the '%s' command"
NO_KEY = "No permissions to access the '%s' key"
NO_CHANNEL = "No permissions to access the '%s' channel"


def _text(raw):
    return raw.decode("utf-8", "replace")


def _channels(name, args):
    if name == b"publish":
        return args[1:2], False
    if name == b"subscribe":
        return args[1:], False
    if name == b"psubscribe":
        return args[1:], True
    return (), False


def denial(user, args):
    name = args[0].lower()
    label = _text(name)
    subcommand = None
    if name in CONTAINERS and len(args) > 1:
        subcommand = _text(args[1].lower())
        label = "%s|%s" % (label, subcommand)
    if not user.can_run(_text(name), subcommand, categories_of(name)):
        return NO_COMMAND % (user.username, label)
    for key, access in keys_of(args):
        if not user.can_access_key(key, access):
            return NO_KEY % _text(key)
    channels, literal = _channels(name, args)
    for channel in channels:
        if not user.can_access_channel(channel, literal):
            return NO_CHANNEL % _text(channel)
    return None
