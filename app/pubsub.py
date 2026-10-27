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

    def subscribe(self, client, channel):
        _add(self._channels, channel, client)
        client.channels.add(channel)

    def unsubscribe(self, client, channel):
        _drop(self._channels, channel, client)
        client.channels.discard(channel)

    def subscription_count(self, client):
        return len(client.channels) + len(client.patterns)

    def remove_client(self, client):
        for channel in list(client.channels):
            self.unsubscribe(client, channel)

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
        return receivers
