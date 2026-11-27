import os
import time

from app.command.keyspec import key_range, keys_of
from app.command.registry import command
from app.command.registry import COMMANDS
from app.errors import RedisError
from app.glob import glob_match
from app.resp.response import bulk
from app.resp.response import OK, array
from app.resp.response import RespBuilder, integer

VERSION = "7.4.0"


def _server(ctx):
    stats = ctx.deps.stats
    return [
        "# Server",
        "redis_version:%s" % VERSION,
        "redis_mode:standalone",
        "process_id:%d" % os.getpid(),
        "tcp_port:%d" % ctx.deps.config.port,
        "uptime_in_seconds:%d" % int(time.time() - stats.started_at),
    ]


def _clients(ctx):
    return ["# Clients", "connected_clients:%d" % ctx.deps.stats.clients]


def _persistence(ctx):
    return [
        "# Persistence",
        "aof_enabled:%d" % (1 if ctx.deps.config.aof.append_only else 0),
        "rdb_last_save_time:%d" % ctx.deps.stats.last_save,
    ]


def _stats(ctx):
    stats = ctx.deps.stats
    return [
        "# Stats",
        "total_connections_received:%d" % stats.connections,
        "total_commands_processed:%d" % stats.commands,
    ]


def _replication(ctx):
    config = ctx.deps.config
    lines = ["# Replication", "role:%s" % ("master" if config.is_master else "slave")]
    offset = ctx.deps.repl.offset
    if config.is_replica:
        replica = ctx.deps.replica
        lines.append("master_host:%s" % config.replica_of.host)
        lines.append("master_port:%d" % config.replica_of.port)
        link_up = replica is not None and replica.connected
        lines.append("master_link_status:%s" % ("up" if link_up else "down"))
        if replica is not None:
            offset = replica.offset
    lines.append("connected_slaves:%d" % len(ctx.deps.repl.replicas))
    lines.append("master_replid:%s" % config.replica_id)
    lines.append("master_repl_offset:%d" % offset)
    return lines


def _keyspace(ctx):
    lines = ["# Keyspace"]
    for index, store in enumerate(ctx.deps.stores):
        names = store.keys()
        if not names:
            continue
        expiring = sum(1 for name in names if store.get(name).expires_at is not None)
        lines.append("db%d:keys=%d,expires=%d,avg_ttl=0" % (index, len(names), expiring))
    return lines


_SECTIONS = {
    "server": _server,
    "clients": _clients,
    "persistence": _persistence,
    "stats": _stats,
    "replication": _replication,
    "keyspace": _keyspace,
}


@command("info", -1)
def info(ctx, args):
    names = [arg.lower().decode("utf-8", "replace") for arg in args]
    if not names or "all" in names or "everything" in names or "default" in names:
        names = list(_SECTIONS)
    blocks = ["\r\n".join(_SECTIONS[name](ctx)) + "\r\n" for name in names if name in _SECTIONS]
    return bulk("\r\n".join(blocks))


def _config_values(config):
    master = config.replica_of
    return {
        "dir": config.dir,
        "dbfilename": config.db_filename,
        "port": str(config.port),
        "bind": config.bind,
        "appendonly": "yes" if config.aof.append_only else "no",
        "appenddirname": config.aof.append_dir_name,
        "appendfilename": config.aof.append_file_name,
        "appendfsync": config.aof.append_fsync,
        "replicaof": "" if master is None else "%s %d" % (master.host, master.port),
        "requirepass": config.require_pass or "",
        "databases": str(config.databases),
    }


def _config_set(ctx, name, value):
    config = ctx.deps.config
    text = value.decode("utf-8", "replace")
    if name == b"appendfsync" and text in ("always", "everysec", "no"):
        config.aof.append_fsync = text
    elif name == b"dbfilename" and text:
        config.db_filename = text
    elif name == b"requirepass":
        config.require_pass = text or None
        default = ctx.deps.acl.default_user
        if text:
            default.reset_passwords()
            default.set_password(text)
        else:
            default.allow_any_password()
    else:
        raise RedisError(
            "ERR Unknown option or number of arguments for CONFIG SET - '%s'"
            % name.decode("utf-8", "replace")
        )


@command("config", -2)
def config_(ctx, args):
    action = args[0].upper()
    if action == b"GET" and len(args) >= 2:
        patterns = [pattern.lower() for pattern in args[1:]]
        flat = []
        for name, value in _config_values(ctx.deps.config).items():
            if any(glob_match(pattern, name.encode()) for pattern in patterns):
                flat += [name, value]
        return array(flat)
    if action == b"SET" and len(args) >= 3 and len(args) % 2 == 1:
        for index in range(1, len(args), 2):
            _config_set(ctx, args[index].lower(), args[index + 1])
        return OK
    raise RedisError(
        "ERR unknown subcommand or wrong number of arguments for 'CONFIG %s'"
        % args[0].decode("utf-8", "replace")
    )


def _get_keys(args):
    spec = COMMANDS.get(args[0].lower()) if args else None
    if spec is None:
        raise RedisError("ERR Invalid command specified")
    if not spec.accepts(len(args)):
        raise RedisError("ERR Invalid number of arguments specified for command")
    names = [key for key, _ in keys_of(args)]
    if not names:
        raise RedisError("ERR The command has no key arguments")
    return array(names)


@command("command", -1)
def command_(ctx, args):
    action = args[0].upper() if args else b""
    if action == b"COUNT":
        return integer(len(COMMANDS))
    if action == b"LIST":
        return array(sorted(COMMANDS))
    if action == b"DOCS":
        return RespBuilder().empty_array().build()
    if action == b"GETKEYS":
        return _get_keys(args[1:])
    builder = RespBuilder().array(len(COMMANDS))
    for name in sorted(COMMANDS):
        spec = COMMANDS[name]
        flag = b"write" if spec.write else b"readonly"
        builder.array(6).bulk_string(name).integer(spec.arity).array_bulk_strings([flag])
        for position in key_range(name):
            builder.integer(position)
    return builder.build()


@command("time", 1)
def time_(ctx, args):
    now = time.time()
    return array([b"%d" % int(now), b"%d" % int((now % 1) * 1000000)])
