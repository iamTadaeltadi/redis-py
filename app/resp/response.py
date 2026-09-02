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
