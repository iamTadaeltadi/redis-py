import asyncio
import time

from app import errors
from app.errors import RedisError
from app.resp.response import OK

GETACK = b"*3\r\n$8\r\nREPLCONF\r\n$6\r\nGETACK\r\n$1\r\n*\r\n"


class ReplicaLink:
    def __init__(self, client, offset):
        self.client = client
        self.ack_offset = offset


class Master:
    def __init__(self, config):
        self.config = config
        self.replicas = {}
        self.offset = 0
        self._ack_event = asyncio.Event()

    def _require_master(self):
        if not self.config.is_master:
            raise RedisError(errors.NOT_MASTER)

    def handle_psync(self, client, snapshot):
        self._require_master()
        header = "+FULLRESYNC %s %d\r\n" % (self.config.replica_id, self.offset)
        self.replicas[client] = ReplicaLink(client, self.offset)
        return header.encode() + b"$%d\r\n" % len(snapshot) + snapshot

    def handle_replconf(self, client, args):
        self._require_master()
        if len(args) >= 2 and args[0].upper() == b"ACK":
            self._update_ack(client, args[1])
            return None
        return OK

    def _update_ack(self, client, raw):
        link = self.replicas.get(client)
        if link is None or not raw.isdigit() or int(raw) <= link.ack_offset:
            return
        link.ack_offset = int(raw)
        self._ack_event.set()
        self._ack_event = asyncio.Event()

    def remove(self, client):
        self.replicas.pop(client, None)

    def propagate(self, payload, client=None):
        if not self.config.is_master:
            return
        self._broadcast(payload)
        if client is not None:
            client.write_offset = self.offset

    def _broadcast(self, payload):
        self.offset += len(payload)
        for link in list(self.replicas.values()):
            if link.client.closed:
                del self.replicas[link.client]
                continue
            link.client.write(payload)

    def _count_acked(self, target):
        return sum(1 for link in self.replicas.values() if link.ack_offset >= target)

    async def wait(self, client, required, timeout_ms):
        target = client.write_offset
        acked = self._count_acked(target)
        if acked >= required or not self.replicas:
            return acked
        self._broadcast(GETACK)
        deadline = None if timeout_ms == 0 else time.monotonic() + timeout_ms / 1000
        while True:
            acked = self._count_acked(target)
            if acked >= required:
                return acked
            remaining = None if deadline is None else deadline - time.monotonic()
            if remaining is not None and remaining <= 0:
                return acked
            try:
                await asyncio.wait_for(self._ack_event.wait(), remaining)
            except asyncio.TimeoutError:
                return self._count_acked(target)
