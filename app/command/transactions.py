from app import errors
from app.client import ClientMode
from app.command.dispatcher import ExecutionMode
from app.command.dispatcher import run
from app.command.registry import command
from app.errors import RedisError
from app.propagation import persist_and_propagate, with_selects
from app.resp.response import NULL_ARRAY
from app.resp.response import OK, RespBuilder, error


@command("multi", 1)
def multi(ctx, args):
    if ctx.client.mode is ClientMode.MULTI:
        raise RedisError(errors.MULTI_NESTED)
    ctx.client.mode = ClientMode.MULTI
    return OK


@command("exec", 1)
async def exec_(ctx, args):
    client = ctx.client
    if client.mode is not ClientMode.MULTI:
        raise RedisError(errors.EXEC_WITHOUT_MULTI)
    client.mode = ClientMode.NORMAL
    queued, client.queue = client.queue, []
    failed, client.queue_failed = client.queue_failed, False
    changed = ctx.db.has_watched_changed(client)
    ctx.db.unwatch(client)
    if failed:
        raise RedisError(errors.EXEC_ABORT)
    if changed:
        return NULL_ARRAY
    transaction = []
    results = []
    for queued_args in queued:
        try:
            reply = await run(client, queued_args, ctx.deps, False, ctx.mode, transaction)
        except RedisError as exc:
            reply = error(exc.message)
        results.append(reply or b"")
    if ctx.mode is ExecutionMode.CLIENT:
        body = with_selects(ctx.deps, transaction)
        if body:
            persist_and_propagate(ctx.deps, client, [[b"MULTI"]] + body + [[b"EXEC"]])
    return RespBuilder().array_bytes(results).build()


@command("discard", 1)
def discard(ctx, args):
    client = ctx.client
    if client.mode is not ClientMode.MULTI:
        raise RedisError(errors.DISCARD_WITHOUT_MULTI)
    client.mode = ClientMode.NORMAL
    client.queue = []
    client.queue_failed = False
    ctx.db.unwatch(client)
    return OK


@command("watch", -2)
def watch(ctx, args):
    if ctx.client.mode is ClientMode.MULTI:
        raise RedisError(errors.WATCH_INSIDE_MULTI)
    ctx.db.watch(ctx.client, args)
    return OK


@command("unwatch", 1)
def unwatch(ctx, args):
    ctx.db.unwatch(ctx.client)
    return OK
