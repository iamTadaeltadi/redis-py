import asyncio
from dataclasses import dataclass, field


class ProtocolError(Exception):
    pass


class ConnectionClosed(Exception):
    pass


SIMPLE_STRING = b"+"
ERROR_REPLY = b"-"
INTEGER_REPLY = b":"
BULK_STRING = b"$"
ARRAY_REPLY = b"*"


@dataclass
class Reply:
    type: bytes
    value: bytes = b""
    integer: int = 0
    elements: list = field(default_factory=list)
    null: bool = False


class Parser:
    def __init__(self, reader):
        self._reader = reader
        self.consumed = 0

    async def parse(self):
        prefix = await self._read_byte()
        if prefix == b"*":
            return await self._parse_array()
        return await self._parse_inline(prefix)

    async def _parse_array(self):
        count = await self._read_number()
        args = []
        for _ in range(count):
            prefix = await self._read_byte()
            if prefix != b"$":
                raise ProtocolError("Protocol error: expected '$', got %r" % prefix.decode("latin-1"))
            length = await self._read_number()
            if length < 0:
                raise ProtocolError("Protocol error: invalid bulk length")
            data = await self._read_exact(length + 2)
            if data[-2:] != b"\r\n":
                raise ProtocolError("Protocol error: missing CRLF after bulk string")
            args.append(data[:-2])
        return args

    async def _parse_inline(self, prefix):
        if prefix == b"\n":
            return []
        try:
            rest = await self._reader.readuntil(b"\n")
        except asyncio.IncompleteReadError as exc:
            raise ConnectionClosed() from exc
        except asyncio.LimitOverrunError as exc:
            raise ProtocolError("Protocol error: too big inline request") from exc
        self.consumed += len(rest)
        return (prefix + rest).split()

    async def parse_reply(self):
        prefix = await self._read_byte()
        if prefix in (SIMPLE_STRING, ERROR_REPLY):
            return Reply(prefix, value=await self._read_line())
        if prefix == INTEGER_REPLY:
            return Reply(prefix, integer=await self._read_number())
        if prefix == BULK_STRING:
            length = await self._read_number()
            if length < 0:
                return Reply(prefix, null=True)
            data = await self._read_exact(length + 2)
            return Reply(prefix, value=data[:-2])
        if prefix == ARRAY_REPLY:
            count = await self._read_number()
            if count < 0:
                return Reply(prefix, null=True)
            elements = [await self.parse_reply() for _ in range(count)]
            return Reply(prefix, elements=elements)
        raise ProtocolError("invalid RESP reply prefix: %r" % prefix.decode("latin-1"))

    async def read_rdb(self):
        prefix = await self._read_byte()
        if prefix != b"$":
            raise ProtocolError("invalid RDB prefix: %r" % prefix.decode("latin-1"))
        length = await self._read_number()
        if length < 0:
            raise ProtocolError("invalid RDB length")
        return await self._read_exact(length)

    async def _read_line(self):
        try:
            line = await self._reader.readuntil(b"\r\n")
        except asyncio.IncompleteReadError as exc:
            raise ConnectionClosed() from exc
        except asyncio.LimitOverrunError as exc:
            raise ProtocolError("Protocol error: line too long") from exc
        self.consumed += len(line)
        return line[:-2]

    async def _read_number(self):
        line = await self._read_line()
        digits = line[1:] if line[:1] == b"-" else line
        if not digits.isdigit():
            raise ProtocolError("Protocol error: invalid length")
        return int(line)

    async def _read_byte(self):
        data = await self._reader.read(1)
        if not data:
            raise ConnectionClosed()
        self.consumed += 1
        return data

    async def _read_exact(self, size):
        try:
            data = await self._reader.readexactly(size)
        except asyncio.IncompleteReadError as exc:
            raise ConnectionClosed() from exc
        self.consumed += size
        return data
