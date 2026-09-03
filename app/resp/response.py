def _to_bytes(value):
    if isinstance(value, str):
        return value.encode()
    return bytes(value)


class RespBuilder:
    def __init__(self):
        self._data = bytearray()

    def array(self, count):
        self._data += b"*%d\r\n" % count
        return self

    def null_bulk_string(self):
        self._data += b"$-1\r\n"
        return self

    def bulk_string(self, data):
        data = _to_bytes(data)
        self._data += b"$%d\r\n" % len(data)
        self._data += data
        self._data += b"\r\n"
        return self

    def simple_string(self, text):
        self._data += b"+" + _to_bytes(text) + b"\r\n"
        return self

    def error(self, text):
        self._data += b"-" + _to_bytes(text) + b"\r\n"
        return self

    def integer(self, value):
        self._data += b":%d\r\n" % value
        return self

    def null_array(self):
        self._data += b"*-1\r\n"
        return self

    def empty_array(self):
        return self.array(0)

    def raw(self, data):
        self._data += data
        return self

    def array_bulk_strings(self, items):
        self.array(len(items))
        for item in items:
            self.bulk_string(item)
        return self

    def array_bytes(self, results):
        self.array(len(results))
        for result in results:
            self.raw(result)
        return self

    def build(self):
        return bytes(self._data)


OK = b"+OK\r\n"
PONG = b"+PONG\r\n"
QUEUED = b"+QUEUED\r\n"
NULL_BULK = b"$-1\r\n"
NULL_ARRAY = b"*-1\r\n"
EMPTY_ARRAY = b"*0\r\n"


def simple(text):
    return b"+" + _to_bytes(text) + b"\r\n"


def error(text):
    return b"-" + _to_bytes(text) + b"\r\n"


def integer(value):
    return b":%d\r\n" % value


def bulk(data):
    if data is None:
        return NULL_BULK
    data = _to_bytes(data)
    return b"$%d\r\n%s\r\n" % (len(data), data)


def array(items):
    return b"*%d\r\n" % len(items) + b"".join(bulk(item) for item in items)


def encode(value):
    if value is None:
        return NULL_BULK
    if isinstance(value, bool):
        return integer(int(value))
    if isinstance(value, int):
        return integer(value)
    if isinstance(value, (bytes, bytearray, str)):
        return bulk(value)
    if isinstance(value, (list, tuple)):
        return b"*%d\r\n" % len(value) + b"".join(encode(item) for item in value)
    raise TypeError("cannot encode %r" % type(value).__name__)
