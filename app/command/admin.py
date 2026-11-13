from app.command.registry import command
from app.resp.response import bulk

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
