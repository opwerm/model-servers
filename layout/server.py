#!/usr/bin/env python3
"""layout-server: the blocks of a scanned page and their reading order.

POST /v1/layout takes a PNG or JPEG as the body, GET /health says when the
model is loaded. No login: put it where only its client can reach it. Nothing
of a page is written to the log or to an answer of an error.
"""

import argparse
import hashlib
import io
import json
import os
import platform
import signal
import socket
import socketserver
import stat
import sys
import threading
import time
import warnings
from http.server import BaseHTTPRequestHandler
from pathlib import Path

# The official onnxruntime wheels send usage events to Microsoft unless this is
# set before the library is loaded.
os.environ["ORT_DISABLE_TELEMETRY"] = "1"

import numpy as np
import onnxruntime
import PIL
from PIL import Image, ImageOps

import pieces
import resize

MAX_BYTES = 32 * 1024 * 1024
MAX_PIXELS = 52_000_000
MAX_CONNECTIONS = 16
WRITE_TIMEOUT = 30
# The pixel limit is checked here, from the header, before anything is decoded.
Image.MAX_IMAGE_PIXELS = None
warnings.simplefilter("ignore")  # Pillow's warnings can quote a file's content


class Refused(Exception):
    def __init__(self, status, word):
        super().__init__(word)
        self.status, self.word = status, word


def decode(body):
    """The picture as the model was run on it: turned by EXIF, RGB."""
    try:
        picture = Image.open(io.BytesIO(body), formats=("PNG", "JPEG"))
        if picture.width * picture.height > MAX_PIXELS:
            raise Refused(413, "too_large")
        return np.asarray(ImageOps.exif_transpose(picture).convert("RGB"))
    except (Refused, MemoryError):
        raise
    except Exception:  # Pillow raises many kinds for a damaged file
        raise Refused(400, "picture") from None


def build_id(model):
    """Changes whenever an answer can change: model, code, libraries, processor."""
    digest = hashlib.sha256()
    for path in (model, pieces.__file__, resize.__file__, __file__):
        with open(path, "rb") as f:
            digest.update(hashlib.file_digest(f, "sha256").digest())
    digest.update(" ".join([onnxruntime.__version__, np.__version__, PIL.__version__, platform.machine()]).encode())
    return "pp-doclayoutv4-" + digest.hexdigest()[:12]


class Layout:
    def __init__(self, model, threads):
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = threads
        options.log_severity_level = 3
        self.session = onnxruntime.InferenceSession(model, sess_options=options, providers=["CPUExecutionProvider"])
        self.names = [output.name for output in self.session.get_outputs()]
        self.build = build_id(model)

    def analyse(self, rgb):
        height, width = rgb.shape[:2]
        outputs = self.session.run(self.names, pieces.model_inputs(rgb))
        return {"build": self.build, "width": width, "height": height,
                "pieces": pieces.pieces_of(outputs, width, height)}


class Deadline(socket.SocketIO):
    """The whole request has to arrive in time, not only each part of it."""

    def __init__(self, sock, seconds):
        super().__init__(sock, "rb")
        self.until = time.monotonic() + seconds

    def readinto(self, buffer):
        left = self.until - time.monotonic()
        if left <= 0:
            raise TimeoutError
        self._sock.settimeout(left)
        return super().readinto(buffer)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "layout-server"
    sys_version = ""

    def setup(self):
        self.connection = self.request
        self.rfile = io.BufferedReader(Deadline(self.request, self.server.read_timeout))
        self.wfile = self.request.makefile("wb")

    def log_message(self, *args):  # the library's lines quote the request
        pass

    def handle_expect_100(self):
        try:
            self.length()
        except Refused as refused:
            self.reply(refused.status, {"error": refused.word})
            return False
        return super().handle_expect_100()

    def send_error(self, code, message=None, explain=None):  # unknown method, bad request line
        self.reply(code, {"error": "request"})

    def reply(self, status, body, headers=()):
        data = json.dumps(body, separators=(",", ":")).encode()
        self.close_connection = True
        self.connection.settimeout(WRITE_TIMEOUT)
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Connection", "close")
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)
        self.wfile.flush()

    def length(self):
        value = self.headers.get("Content-Length", "")
        if not value.isascii() or not value.isdigit() or "Transfer-Encoding" in self.headers:
            raise Refused(400, "request")
        if int(value) > MAX_BYTES:
            raise Refused(413, "too_large")
        return int(value)

    def drain(self):
        """A client that is still sending would lose the answer on close."""
        try:
            self.connection.shutdown(socket.SHUT_WR)
            left = 2 * MAX_BYTES
            while left > 0:
                part = self.rfile.read1(65536)
                if not part:
                    break
                left -= len(part)
        except OSError:
            pass

    def do_GET(self):
        if self.path != "/health":
            self.reply(404, {"error": "unknown"})
        elif self.server.layout is None:
            self.reply(503, {"error": "loading"})
        else:
            self.reply(200, {"build": self.server.layout.build})

    def do_POST(self):
        started = time.monotonic()
        size = pixels = count = 0
        status, body, headers = 500, {"error": "failed"}, ()
        held = read = False
        try:
            if self.path != "/v1/layout":
                raise Refused(404, "unknown")
            size = self.length()
            # The place is taken before the body is read, to bound the memory.
            held = self.server.layout is not None and self.server.places.acquire(blocking=False)
            if not held:
                raise Refused(503, "busy")
            data = self.rfile.read(size)
            if len(data) != size:
                raise Refused(400, "picture")
            read = True
            rgb = decode(data)
            del data
            pixels = rgb.shape[0] * rgb.shape[1]
            body = self.server.layout.analyse(rgb)
            status, count = 200, len(body["pieces"])
        except Refused as refused:
            status, body = refused.status, {"error": refused.word}
            if status == 503:
                headers = (("Retry-After", "2"),)
        except (TimeoutError, ConnectionError):  # the client is gone or too slow
            status = 0
        except Exception as error:  # the type only: a message can quote the page
            print(f"error type={type(error).__name__}", file=sys.stderr, flush=True)
        finally:
            if held:
                self.server.places.release()
        self.close_connection = True
        if status:
            self.reply(status, body, headers)
            if not read:
                self.drain()
        print(f"page status={status} bytes={size} pixels={pixels} pieces={count} "
              f"ms={(time.monotonic() - started) * 1000:.0f}", file=sys.stderr, flush=True)


class Connections(socketserver.ThreadingMixIn):
    daemon_threads = True

    def configure(self, places, read_timeout):
        self.layout = None
        self.places = threading.BoundedSemaphore(places)
        self.open = threading.BoundedSemaphore(MAX_CONNECTIONS)
        self.read_timeout = read_timeout

    def process_request(self, request, client_address):
        if not self.open.acquire(blocking=False):
            self.shutdown_request(request)
            return
        super().process_request(request, client_address)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.open.release()

    def handle_error(self, request, client_address):  # no traceback in the log
        print(f"error type={sys.exc_info()[0].__name__}", file=sys.stderr, flush=True)


class TCPServer(Connections, socketserver.TCPServer):
    allow_reuse_address = True


class UnixServer(Connections, socketserver.UnixStreamServer):
    def server_bind(self):
        path = Path(self.server_address)
        if path.exists() and stat.S_ISSOCK(path.stat().st_mode):
            path.unlink()  # left by an earlier run
        super().server_bind()
        os.chmod(path, 0o660)


def listen(address):
    if address.startswith("unix:"):
        return UnixServer(address.removeprefix("unix:"), Handler)
    host, _, port = address.rpartition(":")
    if ":" in host:
        TCPServer.address_family = socket.AF_INET6
    return TCPServer((host.strip("[]"), int(port)), Handler)


def positive(text):
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("at least 1")
    return value


def main():
    parser = argparse.ArgumentParser(description="Blocks of a scanned page and their reading order.")
    parser.add_argument("--model", default="/models/inference.onnx", help="PP-DocLayoutV4, ONNX")
    parser.add_argument("--listen", default="127.0.0.1:8080", help="host:port or unix:/path")
    parser.add_argument("--threads", type=positive, default=4, help="processor threads for one page")
    parser.add_argument("--places", type=positive, default=1, help="pages at the same time; more get 503")
    parser.add_argument("--read-timeout", type=positive, default=30, help="seconds for a whole request to arrive")
    args = parser.parse_args()

    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    with listen(args.listen) as server:
        server.configure(args.places, args.read_timeout)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        server.layout = Layout(args.model, args.threads)
        print(f"ready build={server.layout.build} threads={args.threads} places={args.places}",
              file=sys.stderr, flush=True)
        threading.Event().wait()


if __name__ == "__main__":
    main()
