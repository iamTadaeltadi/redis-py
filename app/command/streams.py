from app import errors
from app.command.registry import command
from app.errors import RedisError
from app.resp.response import NULL_ARRAY, NULL_BULK, RespBuilder, bulk, integer
from app.store import Stream
from app.store.stream import INVALID_ID, MAX_PART, format_id, parse_id
from app.util import parse_int


def _max_length(args, index):
    if index < len(args) and args[index] in (b"=", b"~"):
        index += 1
    if index >= len(args):
        raise RedisError(errors.SYNTAX)
    threshold = parse_int(args[index])
    if threshold < 0:
        raise RedisError("ERR The MAXLEN argument must be >= 0.")
    return threshold, index + 1


@command("xadd", -5, write=True)
def xadd(ctx, args):
    key = args[0]
    create = True
    threshold = None
    index = 1
    while index < len(args):
        option = args[index].upper()
        if option == b"NOMKSTREAM":
            create = False
            index += 1
        elif option == b"MAXLEN":
            threshold, index = _max_length(args, index + 1)
        else:
            break
    fields = args[index + 1:]
    if not fields or len(fields) % 2:
        raise errors.wrong_args("xadd")
    existing = ctx.db.read(key, Stream)
    if existing is None and not create:
        return NULL_BULK
    stream = existing or Stream()
    entry_id = stream.add(args[index], fields)
    if existing is None:
        ctx.store.set(key, stream)
    else:
        ctx.store.touch(key)
    if threshold is not None:
        stream.trim(threshold)
    ctx.store.notify(key)
    return bulk(format_id(entry_id))
