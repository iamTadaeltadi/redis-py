from app.command.keyspec import KEY_SPECS, MOVABLE
from app.command.registry import COMMANDS

GROUP_CATEGORIES = {
    "strings": "string",
    "keys": "keyspace",
    "lists": "list",
    "hashes": "hash",
    "sets": "set",
    "zsets": "sortedset",
    "bits": "bitmap",
    "geo": "geo",
    "streams": "stream",
    "transactions": "transaction",
    "pubsub": "pubsub",
    "connection": "connection",
    "auth": "connection",
}


def _names(text):
    return frozenset(name.encode() for name in text.split())


ADMIN = _names("acl config save bgsave lastsave psync replconf")
DANGEROUS = ADMIN | _names("flushall flushdb keys info swapdb")
CONNECTION = _names("command wait")
BLOCKING = _names("blpop brpop xread xreadgroup wait")

CATEGORIES = sorted(
    set(GROUP_CATEGORIES.values()) | {"admin", "dangerous", "blocking", "read", "write"}
)


def categories_of(name):
    spec = COMMANDS[name]
    found = set()
    if name in ADMIN:
        found.add("admin")
    elif spec.group in GROUP_CATEGORIES:
        found.add(GROUP_CATEGORIES[spec.group])
    if name in DANGEROUS:
        found.add("dangerous")
    if name in CONNECTION:
        found.add("connection")
    if name in BLOCKING:
        found.add("blocking")
    if spec.write:
        found.add("write")
    elif name in KEY_SPECS or name in MOVABLE:
        found.add("read")
    return found


def commands_in(category):
    return sorted(name for name in COMMANDS if category in categories_of(name))
