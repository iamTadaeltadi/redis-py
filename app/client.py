import itertools
from enum import Enum


class ClientMode(Enum):
    NORMAL = 0
    MULTI = 1
    SUBSCRIBE = 2


_ids = itertools.count(1)


class Client:
    def __init__(self, reader=None, writer=None):
        self.id = next(_ids)
        self.reader = reader
        self.writer = writer
        self.mode = ClientMode.NORMAL
        self.queue = []
        self.watch = {}
        self.write_offset = 0
        self.closed = False
        self.blocked = False
        self.task = None
        self.queue_failed = False
        self.channels = set()
        self.patterns = set()
        self.user = None
        self.name = b""
        self.db = 0

    @property
    def address(self):
        if self.writer is None:
            return ""
        peer = self.writer.get_extra_info("peername")
        if not peer:
            return ""
        return "%s:%d" % (peer[0], peer[1])

    def write(self, data):
        if self.writer is not None and not self.closed:
            self.writer.write(data)

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.writer is not None:
            self.writer.close()
