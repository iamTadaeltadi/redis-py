from app.command.registry import command
from app.errors import RedisError
from app.glob import glob_match
from app.resp.response import bulk
from app.resp.response import OK, array

VERSION = "7.4.0"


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


_SECTIONS = {
    "replication": _replication,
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
