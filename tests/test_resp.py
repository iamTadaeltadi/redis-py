import asyncio
import unittest

from app.resp import RespBuilder
from app.resp import ConnectionClosed, Parser, ProtocolError
from app.resp import response
from app.resp.parser import ARRAY_REPLY, BULK_STRING, ERROR_REPLY, INTEGER_REPLY, SIMPLE_STRING


class RespBuilderTests(unittest.TestCase):
    def test_bulk_string(self):
        self.assertEqual(RespBuilder().bulk_string(b"hello").build(), b"$5\r\nhello\r\n")

    def test_bulk_string_accepts_text(self):
        self.assertEqual(RespBuilder().bulk_string("hi").build(), b"$2\r\nhi\r\n")

    def test_nulls(self):
        self.assertEqual(RespBuilder().null_bulk_string().build(), b"$-1\r\n")
        self.assertEqual(RespBuilder().null_array().build(), b"*-1\r\n")

    def test_simple_string_error_and_integer(self):
        builder = RespBuilder().simple_string("OK").error("ERR boom").integer(-7)
        self.assertEqual(builder.build(), b"+OK\r\n-ERR boom\r\n:-7\r\n")

    def test_array_of_bulk_strings(self):
        data = RespBuilder().array_bulk_strings([b"a", b"bc"]).build()
        self.assertEqual(data, b"*2\r\n$1\r\na\r\n$2\r\nbc\r\n")

    def test_array_bytes_embeds_encoded_replies(self):
        data = RespBuilder().array_bytes([b":1\r\n", b"+OK\r\n"]).build()
        self.assertEqual(data, b"*2\r\n:1\r\n+OK\r\n")

    def test_empty_array(self):
        self.assertEqual(RespBuilder().empty_array().build(), b"*0\r\n")


class ReplyHelperTests(unittest.TestCase):
    def test_bulk_handles_none(self):
        self.assertEqual(response.bulk(None), b"$-1\r\n")
        self.assertEqual(response.bulk(b"x"), b"$1\r\nx\r\n")

    def test_array_mixes_values_and_nulls(self):
        self.assertEqual(response.array([b"a", None]), b"*2\r\n$1\r\na\r\n$-1\r\n")

    def test_encode_nested_values(self):
        data = response.encode([1, b"a", [None, "b"]])
        self.assertEqual(data, b"*3\r\n:1\r\n$1\r\na\r\n*2\r\n$-1\r\n$1\r\nb\r\n")

    def test_encode_rejects_unknown_types(self):
        with self.assertRaises(TypeError):
            response.encode(object())


def make_parser(data):
    reader = asyncio.StreamReader()
    reader.feed_data(data)
    reader.feed_eof()
    return Parser(reader)


class ParserTests(unittest.IsolatedAsyncioTestCase):
    async def test_parses_command_array(self):
        parser = make_parser(b"*2\r\n$4\r\nECHO\r\n$3\r\nhey\r\n")
        self.assertEqual(await parser.parse(), [b"ECHO", b"hey"])

    async def test_arguments_are_binary_safe(self):
        parser = make_parser(b"*1\r\n$4\r\na\r\nb\r\n")
        self.assertEqual(await parser.parse(), [b"a\r\nb"])

    async def test_tracks_consumed_bytes(self):
        first = b"*1\r\n$4\r\nPING\r\n"
        second = b"*2\r\n$3\r\nGET\r\n$1\r\nk\r\n"
        parser = make_parser(first + second)
        await parser.parse()
        self.assertEqual(parser.consumed, len(first))
        await parser.parse()
        self.assertEqual(parser.consumed, len(first) + len(second))

    async def test_empty_array(self):
        parser = make_parser(b"*0\r\n")
        self.assertEqual(await parser.parse(), [])

    async def test_end_of_stream(self):
        parser = make_parser(b"")
        with self.assertRaises(ConnectionClosed):
            await parser.parse()

    async def test_truncated_command(self):
        parser = make_parser(b"*2\r\n$4\r\nECHO\r\n$3\r\nhe")
        with self.assertRaises(ConnectionClosed):
            await parser.parse()

    async def test_rejects_non_bulk_element(self):
        parser = make_parser(b"*1\r\n+OK\r\n")
        with self.assertRaises(ProtocolError):
            await parser.parse()

    async def test_rejects_missing_terminator(self):
        parser = make_parser(b"*1\r\n$2\r\nabXX")
        with self.assertRaises(ProtocolError):
            await parser.parse()

    async def test_inline_command(self):
        parser = make_parser(b"SET  key value\r\nPING\n")
        self.assertEqual(await parser.parse(), [b"SET", b"key", b"value"])
        self.assertEqual(await parser.parse(), [b"PING"])

    async def test_blank_inline_line(self):
        parser = make_parser(b"\r\n")
        self.assertEqual(await parser.parse(), [])

    async def test_parses_replies(self):
        parser = make_parser(b"+PONG\r\n-ERR no\r\n:42\r\n$3\r\nabc\r\n$-1\r\n")
        pong = await parser.parse_reply()
        self.assertEqual((pong.type, pong.value), (SIMPLE_STRING, b"PONG"))
        failure = await parser.parse_reply()
        self.assertEqual((failure.type, failure.value), (ERROR_REPLY, b"ERR no"))
        number = await parser.parse_reply()
        self.assertEqual((number.type, number.integer), (INTEGER_REPLY, 42))
        text = await parser.parse_reply()
        self.assertEqual((text.type, text.value), (BULK_STRING, b"abc"))
        self.assertTrue((await parser.parse_reply()).null)

    async def test_parses_nested_array_reply(self):
        parser = make_parser(b"*2\r\n:1\r\n*1\r\n$1\r\na\r\n")
        reply = await parser.parse_reply()
        self.assertEqual(reply.type, ARRAY_REPLY)
        self.assertEqual(reply.elements[0].integer, 1)
        self.assertEqual(reply.elements[1].elements[0].value, b"a")

    async def test_reads_rdb_payload_without_trailing_crlf(self):
        parser = make_parser(b"$5\r\nREDIS*1\r\n$4\r\nPING\r\n")
        self.assertEqual(await parser.read_rdb(), b"REDIS")
        self.assertEqual(await parser.parse(), [b"PING"])
