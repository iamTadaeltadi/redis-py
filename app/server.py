import asyncio
import logging
import os

from app.acl.manager import AclManager
from app.aof import aof
from app.client import Client
from app.command import Deps, execute
from app.command import replay
from app.config import Config
from app.database import Database
from app.errors import QuitSignal, RedisError
from app.persistence import rdb
from app.pubsub import PubSub
from app.replication.master import Master
from app.replication.replica import Replica
from app.resp import ConnectionClosed, Parser, ProtocolError
from app.resp.response import OK, error
from app.stats import Stats
from app.store import Store

log = logging.getLogger("redis")

READ_LIMIT = 1 << 26


def build_deps(config=None):
    config = config or Config()
    store = Store()
    deps = Deps(store=store, db=Database(store), config=config)
    deps.pubsub = PubSub()
    deps.acl = AclManager()
    if config.require_pass:
        deps.acl.default_user.set_password(config.require_pass)
    deps.stats = Stats()
    deps.repl = Master(config)
    return deps


class Server:
    def __init__(self, config=None):
        self.deps = build_deps(config)
        self.config = self.deps.config
        self._server = None
        self._clients = set()
        self._tasks = []

    @property
    def port(self):
        return self._server.sockets[0].getsockname()[1]

    async def start(self):
        if self.config.aof.append_only:
            aof.initialize(self.config)
            applied = await replay(aof.read_all(self.config), self.deps)
            log.info("replayed %d commands from the append only file", applied)
            self.deps.aof = aof.open_aof(self.config)
        else:
            self._load_snapshot()
        self._server = await asyncio.start_server(
            self._handle, self.config.bind, self.config.port, limit=READ_LIMIT
        )
        self._tasks.append(asyncio.create_task(self._expire_loop()))
        self._tasks.append(asyncio.create_task(self._fsync_loop()))
        if self.config.is_replica:
            self.deps.replica = Replica(self.config, self.deps)
            self._tasks.append(asyncio.create_task(self.deps.replica.run()))
        log.info("listening on %s:%d", self.config.bind, self.port)

    async def serve_forever(self):
        await self.start()
        async with self._server:
            await self._server.serve_forever()

    async def close(self):
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        for client in list(self._clients):
            client.close()
        if self._server is not None:
            self._server.close()
            try:
                await asyncio.wait_for(self._server.wait_closed(), 2)
            except asyncio.TimeoutError:
                pass
        if self.deps.aof is not None:
            self.deps.aof.close()
            self.deps.aof = None

    def _load_snapshot(self):
        if self.config.is_replica:
            return
        path = os.path.join(self.config.dir, self.config.db_filename)
        try:
            with open(path, "rb") as handle:
                data = handle.read()
        except FileNotFoundError:
            return
        entries = rdb.decode(data)
        for entry in entries:
            self.deps.store.set(entry.key, entry.value, entry.expires_at)
        log.info("loaded %d keys from %s", len(entries), path)

    async def _expire_loop(self):
        while True:
            await asyncio.sleep(0.1)
            for store in self.deps.stores:
                store.expire_cycle()

    async def _fsync_loop(self):
        while True:
            await asyncio.sleep(1)
            if self.deps.aof is not None and self.config.aof.append_fsync == "everysec":
                self.deps.aof.sync()

    async def _handle(self, reader, writer):
        client = Client(reader, writer)
        self._clients.add(client)
        client.task = asyncio.current_task()
        client.user = self.deps.acl.initial_user()
        self.deps.stats.connections += 1
        self.deps.stats.clients += 1
        try:
            await self._serve(client)
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            self._disconnect(client)

    async def _serve(self, client):
        incoming = asyncio.Queue(maxsize=16)
        feeder = asyncio.create_task(self._read_commands(client, incoming))
        try:
            while True:
                args = await incoming.get()
                if args is None:
                    return
                if isinstance(args, ProtocolError):
                    client.write(error("ERR %s" % args))
                    return
                if not args:
                    continue
                try:
                    reply = await execute(client, args, self.deps)
                except QuitSignal:
                    client.write(OK)
                    return
                except RedisError as exc:
                    reply = error(exc.message)
                except Exception:
                    log.exception("command failed: %r", args[0])
                    reply = error("ERR internal error")
                if reply:
                    client.write(reply)
                    await client.writer.drain()
        finally:
            feeder.cancel()

    async def _read_commands(self, client, incoming):
        parser = Parser(client.reader)
        try:
            while True:
                await incoming.put(await parser.parse())
        except ProtocolError as exc:
            await incoming.put(exc)
        except (ConnectionClosed, ConnectionError):
            if client.blocked:
                client.task.cancel()
            await incoming.put(None)

    def _disconnect(self, client):
        self._clients.discard(client)
        self.deps.stats.clients -= 1
        self.deps.db.unwatch(client)
        self.deps.pubsub.remove_client(client)
        self.deps.repl.remove(client)
        client.close()
