from app import errors
from app.command.registry import command
from app.errors import RedisError
from app.resp.response import NULL_BULK, OK, array, bulk, integer
from app.util import INT64_MAX, INT64_MIN, format_float, now_ms, parse_float, parse_int

_EXPIRY_UNITS = {
    b"EX": (1000, False),
    b"PX": (1, False),
}


class SetOptions:
    def __init__(self):
        self.expires_at = None


def _expiry(option, raw, name):
    amount = parse_int(raw)
    if amount <= 0:
        raise RedisError("ERR invalid expire time in '%s' command" % name)
    unit, absolute = _EXPIRY_UNITS[option]
    return amount * unit + (0 if absolute else now_ms())


def _parse_set_options(args):
    options = SetOptions()
    index = 0
    while index < len(args):
        name = args[index].upper()
        if name in _EXPIRY_UNITS:
            if index + 1 >= len(args) or options.expires_at is not None:
                raise RedisError(errors.SYNTAX)
            options.expires_at = _expiry(name, args[index + 1], "set")
            index += 2
            continue
        raise RedisError(errors.SYNTAX)
    return options


@command("get", 2)
def get(ctx, args):
    return bulk(ctx.db.read(args[0], bytes))


@command("set", -3, write=True)
def set_(ctx, args):
    key, value = args[0], args[1]
    options = _parse_set_options(args[2:])
    ctx.store.set(key, value, options.expires_at)
    return OK
