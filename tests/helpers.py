import unittest

from app.client import Client
from app.command import execute
from app.errors import RedisError
from app.server import build_deps


class ErrorReply:
    def __init__(self, message):
        self.message = message

    def __repr__(self):
        return "ErrorReply(%r)" % self.message


class FakeWriter:
    def __init__(self):
        self.data = bytearray()
        self.closed = False

    def write(self, data):
        self.data += data

    async def drain(self):
        return None

    def close(self):
        self.closed = True

    def get_extra_info(self, name):
        return ("127.0.0.1", 0)

    def take(self):
        data = bytes(self.data)
        self.data.clear()
        return data


def _decode_at(data, position):
    end = data.index(b"\r\n", position)
    prefix = data[position:position + 1]
    line = data[position + 1:end]
    position = end + 2
    if prefix == b"+":
        return line.decode(), position
    if prefix == b"-":
        return ErrorReply(line.decode()), position
    if prefix == b":":
        return int(line), position
    if prefix == b"$":
        length = int(line)
        if length < 0:
            return None, position
        return data[position:position + length], position + length + 2
    if prefix == b"*":
        count = int(line)
        if count < 0:
            return None, position
        items = []
        for _ in range(count):
            item, position = _decode_at(data, position)
            items.append(item)
        return items, position
    raise ValueError("unexpected reply prefix %r" % prefix)


def decode_all(data):
    values = []
    position = 0
    while position < len(data):
        value, position = _decode_at(data, position)
        values.append(value)
    return values


def decode(data):
    return decode_all(data)[0]


def to_args(args):
    return [arg if isinstance(arg, bytes) else str(arg).encode() for arg in args]


class CommandTestCase(unittest.IsolatedAsyncioTestCase):
    def make_config(self):
        return None

    def setUp(self):
        self.deps = build_deps(self.make_config())
        self.client = self.new_client()

    def new_client(self):
        client = Client(None, FakeWriter())
        client.user = self.deps.acl.initial_user()
        return client

    async def raw(self, *args, client=None):
        return await execute(client or self.client, to_args(args), self.deps)

    async def cmd(self, *args, client=None):
        try:
            reply = await self.raw(*args, client=client)
        except RedisError as exc:
            return ErrorReply(exc.message)
        return None if reply is None else decode(reply)

    def assertError(self, reply, prefix):
        self.assertIsInstance(reply, ErrorReply)
        self.assertTrue(reply.message.startswith(prefix), reply.message)
