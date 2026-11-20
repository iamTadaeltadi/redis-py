import os
import time

from app.command.registry import command
from app.errors import RedisError
from app.persistence import rdb
from app.resp.response import OK, integer, simple


def write_snapshot(deps):
    config = deps.config
    path = os.path.join(config.dir, config.db_filename)
    temporary = path + ".tmp"
    try:
        with open(temporary, "wb") as handle:
            handle.write(rdb.encode(deps.stores))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except OSError as exc:
        raise RedisError("ERR %s" % exc) from exc
    deps.stats.last_save = int(time.time())


@command("save", 1)
def save(ctx, args):
    write_snapshot(ctx.deps)
    return OK


@command("bgsave", -1)
def bgsave(ctx, args):
    write_snapshot(ctx.deps)
    return simple("Background saving started")


@command("lastsave", 1)
def lastsave(ctx, args):
    return integer(ctx.deps.stats.last_save)
