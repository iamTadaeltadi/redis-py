import asyncio
import inspect
import logging
from dataclasses import dataclass
from enum import Enum

from app import errors
from app.acl.manager import AclManager
from app.aof.aof import Aof
from app.client import Client
from app.client import ClientMode
from app.command.permissions import denial
from app.command.registry import COMMANDS
from app.config import Config
from app.database import Database
from app.errors import RedisError
from app.propagation import persist_and_propagate, with_selects
from app.pubsub import PubSub
from app.replication.master import Master
from app.resp.parser import ConnectionClosed, Parser, ProtocolError
from app.resp.response import QUEUED
from app.stats import Stats
from app.store import Store

log = logging.getLogger("redis")


class ExecutionMode(Enum):
    CLIENT = 0
    REPLICATION = 1
    LOADING = 2


@dataclass
class Deps:
    store: Store
    db: Database
    config: Config = None
    pubsub: PubSub = None
    acl: AclManager = None
    aof: Aof = None
    stats: Stats = None
    repl: Master = None
    replica: object = None
    stores: list = None
    databases: list = None
    propagated_db: int = 0

    def __post_init__(self):
        if self.stores is None:
            count = 16 if self.config is None else self.config.databases
            self.stores = [self.store] + [Store() for _ in range(count - 1)]
        if self.databases is None:
            self.databases = [self.db] + [Database(store) for store in self.stores[1:]]


class Context:
    def __init__(self, client, deps, mode, transaction=None):
        self.client = client
        self.deps = deps
        self.mode = mode
        self.transaction = transaction
        self.store = deps.stores[client.db]
        self.db = deps.databases[client.db]
        self.propagation = None

    @property
    def can_block(self):
        return self.mode is ExecutionMode.CLIENT and self.transaction is None

    async def block(self, keys, timeout):
        self.client.blocked = True
        try:
            return await self.store.wait(keys, timeout)
        finally:
            self.client.blocked = False

    def rewrite(self, *commands):
        self.propagation = list(commands)


NO_AUTH_COMMANDS = frozenset([b"auth", b"hello", b"quit"])
PUBSUB_COMMANDS = frozenset([b"subscribe", b"unsubscribe", b"psubscribe", b"punsubscribe"])
SUBSCRIBE_ALLOWED = PUBSUB_COMMANDS | frozenset([b"ping", b"quit"])
TRANSACTION_CONTROL = frozenset([b"multi", b"exec", b"discard", b"watch", b"quit"])


def queue_command(client, args):
    client.queue.append(list(args))
    return QUEUED


def authorize(client, args):
    user = client.user
    if user is None:
        raise RedisError(errors.NO_AUTH)
    if user.unrestricted:
        return
    reason = denial(user, args)
    if reason is None:
        return
    if client.mode is ClientMode.MULTI:
        client.queue_failed = True
    raise RedisError("NOPERM " + reason)


async def run(client, args, deps, persist, mode, transaction=None):
    if not args:
        raise RedisError(errors.EMPTY_COMMAND)
    name = args[0].lower()
    spec = COMMANDS.get(name)
    if spec is None or not spec.accepts(len(args)):
        if client.mode is ClientMode.MULTI:
            client.queue_failed = True
        if spec is None:
            raise errors.unknown_command(args[0], args[1:])
        raise errors.wrong_args(name.decode())
    if mode is ExecutionMode.CLIENT and name not in NO_AUTH_COMMANDS:
        authorize(client, args)
    if client.mode is ClientMode.SUBSCRIBE and name not in SUBSCRIBE_ALLOWED:
        raise errors.subscribe_context(name)
    if spec.write and mode is ExecutionMode.CLIENT and deps.config.is_replica:
        raise RedisError(errors.READ_ONLY)
    if client.mode is ClientMode.MULTI and name not in TRANSACTION_CONTROL:
        if name in PUBSUB_COMMANDS:
            raise RedisError(errors.SUBSCRIBE_INSIDE_MULTI)
        return queue_command(client, args)
    ctx = Context(client, deps, mode, transaction)
    result = spec.handler(ctx, args[1:])
    if inspect.isawaitable(result):
        result = await result
    if spec.write:
        commands = [args] if ctx.propagation is None else ctx.propagation
        if persist:
            persist_and_propagate(deps, client, with_selects(deps, [(client.db, commands)]))
        elif transaction is not None:
            transaction.append((client.db, commands))
    return result


async def execute(client, args, deps):
    deps.stats.commands += 1
    return await run(client, args, deps, True, ExecutionMode.CLIENT)


async def execute_replica(client, args, deps):
    return await run(client, args, deps, False, ExecutionMode.REPLICATION)


async def replay(data, deps):
    reader = asyncio.StreamReader(limit=1 << 26)
    reader.feed_data(data)
    reader.feed_eof()
    parser = Parser(reader)
    client = Client()
    applied = 0
    while True:
        try:
            args = await parser.parse()
        except ConnectionClosed:
            break
        except ProtocolError as exc:
            log.warning("stopping AOF replay after error: %s", exc)
            break
        if not args:
            continue
        try:
            await run(client, args, deps, False, ExecutionMode.LOADING)
        except RedisError as exc:
            log.warning("stopping AOF replay at %r: %s", args[0], exc.message)
            break
        applied += 1
    deps.propagated_db = client.db
    return applied
