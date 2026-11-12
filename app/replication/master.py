from app import errors
from app.errors import RedisError
from app.resp.response import OK


class ReplicaLink:
    def __init__(self, client, offset):
        self.client = client
        self.ack_offset = offset


class Master:
    def __init__(self, config):
        self.config = config
        self.replicas = {}
        self.offset = 0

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
