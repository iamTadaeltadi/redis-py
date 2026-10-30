from app.glob import glob_match
from app.resp.response import RespBuilder


def _add(registry, name, client):
    registry.setdefault(name, set()).add(client)


def _drop(registry, name, client):
    clients = registry.get(name)
    if clients is None:
        return
    clients.discard(client)
    if not clients:
        del registry[name]


class PubSub:
    def __init__(self):
        self._channels = {}
        self._patterns = {}

    def subscribe(self, client, channel):
        _add(self._channels, channel, client)
        client.channels.add(channel)

    def unsubscribe(self, client, channel):
        _drop(self._channels, channel, client)
        client.channels.discard(channel)

    def psubscribe(self, client, pattern):
        _add(self._patterns, pattern, client)
        client.patterns.add(pattern)

    def punsubscribe(self, client, pattern):
        _drop(self._patterns, pattern, client)
        client.patterns.discard(pattern)

    def subscription_count(self, client):
        return len(client.channels) + len(client.patterns)

    def remove_client(self, client):
        for channel in list(client.channels):
            self.unsubscribe(client, channel)
        for pattern in list(client.patterns):
            self.punsubscribe(client, pattern)

    def publish(self, channel, message):
        receivers = 0
        payload = (
            RespBuilder()
            .array(3)
            .bulk_string(b"message")
            .bulk_string(channel)
            .bulk_string(message)
            .build()
        )
        for client in list(self._channels.get(channel, ())):
            client.write(payload)
            receivers += 1
        for pattern, clients in list(self._patterns.items()):
            if not glob_match(pattern, channel):
                continue
            payload = (
                RespBuilder()
                .array(4)
                .bulk_string(b"pmessage")
                .bulk_string(pattern)
                .bulk_string(channel)
                .bulk_string(message)
                .build()
            )
            for client in list(clients):
                client.write(payload)
                receivers += 1
        return receivers

    def channels(self, pattern=None):
        names = sorted(self._channels)
        if pattern is None:
            return names
        return [name for name in names if glob_match(pattern, name)]

    def subscribers(self, channel):
        return len(self._channels.get(channel, ()))

    def pattern_count(self):
        return len(self._patterns)
