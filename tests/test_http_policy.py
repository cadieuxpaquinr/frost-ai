import io
from email.message import Message
import unittest

from inv.http_policy import content_length, read_object


class RequestPolicy(unittest.TestCase):
    def test_exact_object(self):
        raw = '{"name":"crème"}'.encode()
        self.assertEqual(read_object(io.BytesIO(raw), len(raw), 40), {"name": "crème"})
        for size, limit in [(len(raw) + 1, 40), (len(raw), 4), (0, 40)]:
            with self.assertRaises(ValueError):
                read_object(io.BytesIO(raw), size, limit)
        for raw in (b"[]", b'{"a":1,"a":2}', b'{"a":NaN}', rb'{"a":"\ud800"}'):
            with self.assertRaises(ValueError):
                read_object(io.BytesIO(raw), len(raw), 40)

    def test_one_request_size(self):
        headers = Message()
        headers["Host"] = "localhost"
        headers["Content-Length"] = "2"
        self.assertEqual(content_length(headers, "POST"), 2)
        with self.assertRaises(ValueError):
            content_length(headers, "GET")
        for k, v in [
            ("Host", "localhost"),
            ("Content-Length", "2"),
            ("Transfer-Encoding", "chunked"),
        ]:
            h = Message()
            for name, value in headers.items():
                h[name] = value
            h[k] = v
            with self.assertRaises(ValueError):
                content_length(h, "POST")
