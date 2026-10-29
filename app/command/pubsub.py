from app.client import ClientMode
from app.command.registry import command
from app.resp.response import RespBuilder, integer
def _reply(kind, name, count):
    builder = RespBuilder().array(3).bulk_string(kind)
    if name is None:
        builder.null_bulk_string()
    else:
        builder.bulk_string(name)
    return builder.integer(count).build()


def _sync_mode(ctx):
    if ctx.deps.pubsub.subscription_count(ctx.client) > 0:
        ctx.client.mode = ClientMode.SUBSCRIBE
    elif ctx.client.mode is ClientMode.SUBSCRIBE:
        ctx.client.mode = ClientMode.NORMAL


def _change(ctx, kind, names, action):
    pubsub = ctx.deps.pubsub
    replies = []
    for name in names:
        action(ctx.client, name)
        replies.append(_reply(kind, name, pubsub.subscription_count(ctx.client)))
    if not replies:
        replies.append(_reply(kind, None, pubsub.subscription_count(ctx.client)))
    _sync_mode(ctx)
    return b"".join(replies)


@command("subscribe", -2)
def subscribe(ctx, args):
    return _change(ctx, b"subscribe", args, ctx.deps.pubsub.subscribe)


@command("unsubscribe", -1)
def unsubscribe(ctx, args):
    names = args or sorted(ctx.client.channels)
    return _change(ctx, b"unsubscribe", names, ctx.deps.pubsub.unsubscribe)


@command("publish", 3)
def publish(ctx, args):
    return integer(ctx.deps.pubsub.publish(args[0], args[1]))


@command("psubscribe", -2)
def psubscribe(ctx, args):
    return _change(ctx, b"psubscribe", args, ctx.deps.pubsub.psubscribe)


@command("punsubscribe", -1)
def punsubscribe(ctx, args):
    names = args or sorted(ctx.client.patterns)
    return _change(ctx, b"punsubscribe", names, ctx.deps.pubsub.punsubscribe)
