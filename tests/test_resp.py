import unittest

from app.resp import RespBuilder
from app.resp import response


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
