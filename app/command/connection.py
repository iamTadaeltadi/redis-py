from app import errors
from app.client import ClientMode
from app.command.registry import command
from app.errors import QuitSignal
from app.errors import RedisError
from app.resp.response import OK, integer
from app.resp.response import RespBuilder
from app.resp.response import PONG, bulk
from app.util import parse_int


def database_index(ctx, raw):
    index = parse_int(raw, "ERR invalid DB index")
    if not 0 <= index < len(ctx.deps.stores):
        raise RedisError("ERR DB index is out of range")
    return index


@command("ping", -1)
def ping(ctx, args):
    if len(args) > 1:
        raise errors.wrong_args("ping")
    if ctx.client.mode is ClientMode.SUBSCRIBE:
        payload = args[0] if args else b""
        return RespBuilder().array(2).bulk_string(b"pong").bulk_string(payload).build()
    if args:
        return bulk(args[0])
    return PONG


@command("echo", 2)
def echo(ctx, args):
    return bulk(args[0])


@command("quit", -1)
def quit_(ctx, args):
    raise QuitSignal()


@command("select", 2)
def select(ctx, args):
    ctx.client.db = database_index(ctx, args[0])
    return OK


@command("client", -2)
def client_(ctx, args):
    action = args[0].upper()
    client = ctx.client
    if action == b"ID" and len(args) == 1:
        return integer(client.id)
    if action == b"GETNAME" and len(args) == 1:
        return bulk(client.name or None)
    if action == b"SETNAME" and len(args) == 2:
        if b" " in args[1] or b"\n" in args[1]:
            raise RedisError("ERR Client names cannot contain spaces, newlines or special characters.")
        client.name = args[1]
        return OK
    if action == b"SETINFO" and len(args) == 3:
        return OK
    if action == b"INFO" and len(args) == 1:
        name = client.name.decode("utf-8", "replace")
        line = "id=%d addr=%s name=%s db=%d" % (client.id, client.address, name, client.db)
        return bulk(line + "\n")
    raise RedisError(
        "ERR unknown subcommand '%s'. Try CLIENT HELP." % args[0].decode("utf-8", "replace")
    )


@command("hello", -1)
def hello(ctx, args):
    if args and args[0] != b"2":
        raise RedisError("NOPROTO unsupported protocol version")
    role = b"master" if ctx.deps.config.is_master else b"replica"
    builder = RespBuilder().array(14)
    builder.bulk_string(b"server").bulk_string(b"redis")
    builder.bulk_string(b"version").bulk_string(b"7.4.0")
    builder.bulk_string(b"proto").integer(2)
    builder.bulk_string(b"id").integer(ctx.client.id)
    builder.bulk_string(b"mode").bulk_string(b"standalone")
    builder.bulk_string(b"role").bulk_string(role)
    builder.bulk_string(b"modules").empty_array()
    return builder.build()
