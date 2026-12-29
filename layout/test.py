"""Faults that can happen without the model noticing. Run with the server's
libraries: smoke.sh does it inside the image."""

import http.client
import io
import socket
import struct
import threading
import unittest
import zlib

from PIL import Image

import pieces
import server


def png(width, height):
    """Only the header says the size: enough for a limit that reads no pixels."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    head = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(b"")) + chunk(b"IEND", b"")


def block(label, *box):
    return {"label": label, "box": list(box)}


class Decode(unittest.TestCase):
    def test_turned_by_exif(self):
        picture, data, exif = Image.new("RGB", (30, 20)), io.BytesIO(), Image.Exif()
        exif[0x0112] = 6  # a quarter turn
        picture.save(data, "JPEG", exif=exif)
        self.assertEqual(server.decode(data.getvalue()).shape, (30, 20, 3))

    def test_too_many_pixels_and_other_formats(self):
        other = io.BytesIO()
        Image.new("RGB", (8, 8)).save(other, "BMP")
        for body, status in ((png(20000, 20000), 413), (other.getvalue(), 400)):
            with self.assertRaises(server.Refused) as caught:
                server.decode(body)
            self.assertEqual(caught.exception.status, status)


class Merge(unittest.TestCase):
    def test_text_that_goes_on_in_the_next_column(self):
        got = pieces.merge_blocks([block("text", 0, 500, 400, 600), block("text", 420, 100, 820, 200)])
        self.assertEqual(got, [{"label": "text", "boxes": [[0, 500, 400, 600], [420, 100, 820, 200]],
                                "aligns": ["center"]}])

    def test_a_group_too_tall_for_one_picture_stays_apart(self):
        got = pieces.merge_blocks([block("text", 0, 500, 100, 900), block("text", 120, 100, 220, 600)])
        self.assertEqual([p["aligns"] for p in got], [[], []])


class Served(unittest.TestCase):
    def serve(self, read_timeout=30):
        listening = server.listen("127.0.0.1:0")
        listening.configure(1, read_timeout)
        listening.layout = object()  # no request here gets as far as the model
        threading.Thread(target=listening.serve_forever, daemon=True).start()
        self.addCleanup(listening.server_close)
        self.addCleanup(listening.shutdown)
        return listening

    def post(self, listening, headers, body=b""):
        client = http.client.HTTPConnection("127.0.0.1", listening.server_address[1], timeout=30)
        self.addCleanup(client.close)
        client.request("POST", "/v1/layout", body, headers)
        answer = client.getresponse()
        return answer.status, answer.getheader("Retry-After"), answer.read()

    def test_busy_reaches_a_client_that_is_still_sending(self):
        listening = self.serve()
        listening.places.acquire()
        status, retry, body = self.post(listening, {}, bytes(8 * 1024 * 1024))
        self.assertEqual((status, retry, body), (503, "2", b'{"error":"busy"}'))

    def test_too_many_bytes(self):
        listening = self.serve()
        status = self.post(listening, {"Content-Length": str(server.MAX_BYTES + 1)})[0]
        self.assertEqual(status, 413)

    def test_a_slow_request_does_not_keep_the_place(self):
        listening = self.serve(read_timeout=1)
        with socket.create_connection(("127.0.0.1", listening.server_address[1]), timeout=30) as slow:
            slow.sendall(b"POST /v1/layout HTTP/1.1\r\nContent-Length: 100\r\n\r\nabc")
            while slow.recv(1000):  # until the server gives up
                pass
        self.assertTrue(listening.places.acquire(timeout=5))


if __name__ == "__main__":
    unittest.main()
