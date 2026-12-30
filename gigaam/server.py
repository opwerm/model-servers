#!/usr/bin/env python3
"""gigaam-server: speech to text with GigaAM Multilingual, on the processor.

POST /v1/audio/transcriptions takes a multipart form as the OpenAI API does,
GET /health says when the model is loaded. No login: put it where only its
client can reach it. Nothing of a recording, of its text or of its name is
written to the log or to an answer of an error.
"""

import argparse
import contextlib
import email.message
import hashlib
import io
import json
import os
import re
import select
import shutil
import signal
import socket
import socketserver
import stat
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import pieces

MAX_CONNECTIONS = 16
MAX_FIELDS = 16
WRITE_TIMEOUT = 30
RETRY_AFTER = "5"
# A second recording waits this long for the place, so that one that follows a
# client that gave up is not refused while the server is still stopping.
PLACE_WAIT = 3
WATCH_SECONDS = 0.1
TMP_PREFIX = "gigaam-"
BYTES_PER_SAMPLE = 4  # f32le


class Refused(Exception):
    def __init__(self, status, word):
        super().__init__(word)
        self.status, self.word = status, word


def container(head):
    """ffmpeg's name of the reader for a file that starts like this. The reader
    is chosen here and forced, so that the content cannot choose another one."""
    if head[:4] == b"OggS":
        return "ogg"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "wav"
    if head[:4] == b"fLaC":
        return "flac"
    if head[:3] == b"ID3" or (len(head) > 1 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0):
        return "mp3"
    if head[4:8] == b"ftyp":
        return "mov"
    if head[:4] == b"\x1a\x45\xdf\xa3":
        return "matroska"
    raise Refused(415, "audio")


def decode(ffmpeg, source, target, max_seconds, timeout):
    """The sound of `source` as mono 16 kHz f32le in `target`. Returns the
    number of samples."""
    with open(source, "rb") as f:
        reader = container(f.read(12))
    # -t before -i limits what is read; one second more shows that it was longer.
    command = [ffmpeg, "-nostdin", "-y", "-v", "quiet", "-max_alloc", str(1 << 28),
               "-protocol_whitelist", "file", "-t", str(max_seconds + 1), "-f", reader]
    if reader == "mov":
        command += ["-enable_drefs", "0"]  # no data from other files
    command += ["-i", str(source), "-map", "0:a:0", "-vn", "-ac", "1", "-ar", str(pieces.RATE),
                "-c:a", "pcm_f32le", "-f", "f32le", str(target)]
    try:
        # ffmpeg's messages quote the file, so they go nowhere.
        done = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=max(timeout, 1))
    except subprocess.TimeoutExpired:
        raise Refused(408, "timeout") from None
    if done.returncode != 0 or not target.exists():
        raise Refused(400, "audio")
    samples = target.stat().st_size // BYTES_PER_SAMPLE
    if samples == 0:
        raise Refused(400, "audio")
    if samples > max_seconds * pieces.RATE:
        raise Refused(413, "too_long")
    return samples


class Engine:
    """transcribe.cpp with the model and the voice detector. One call at a
    time: the server has one place."""

    def __init__(self, model, vad, threads, ffmpeg):
        import transcribe_cpp  # loads libtranscribe (TRANSCRIBE_LIBRARY)

        transcribe_cpp.set_log_callback(None)
        self.model = transcribe_cpp.Model(model, backend="cpu")
        self.detector = transcribe_cpp.Model(vad, backend="cpu")
        self.session = self.model.session(n_threads=threads)
        self.vad = self.detector.vad_session(n_threads=1)
        self.languages = frozenset(self.model.capabilities.languages)
        self.build = build_id([__file__, pieces.__file__, model, vad, ffmpeg] + libraries(), threads)

    def detect(self, samples):
        found = self.vad.run(samples, min_silence_ms=300, speech_pad_ms=200,
                             max_speech_ms=pieces.MAX_PIECE * 1000 // pieces.RATE)
        return [(s.start_sample, s.end_sample) for s in found.segments]

    @contextlib.contextmanager
    def watched(self, deadline, gone):
        """Stops the engine's run when the time is over or the client has
        closed. It asks again and again: a run forgets an earlier stop."""
        done = threading.Event()

        def watch():
            while not done.wait(WATCH_SECONDS):
                if time.monotonic() >= deadline or gone():
                    self.session.cancel()

        watcher = threading.Thread(target=watch, daemon=True)
        watcher.start()
        try:
            yield
        finally:
            done.set()
            watcher.join()

    def transcribe(self, pcm, total, language, deadline, gone):
        """[(start, end, text)] of the recording in `pcm`."""
        # A language the model was not trained on is not passed: it then
        # works without one, as with "auto".
        language = language if language in self.languages else None
        with open(pcm, "rb") as f:
            def read(start, count):
                f.seek(start * BYTES_PER_SAMPLE)
                return f.read(count * BYTES_PER_SAMPLE)

            spans = pieces.pack(pieces.speech(total, read, self.detect))
            found = []
            for start, end in spans:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise Refused(408, "timeout")
                if gone():
                    raise ConnectionError
                try:
                    with self.watched(deadline, gone):
                        text = self.session.run(read(start, end - start), language=language).text.strip()
                except Exception:
                    if time.monotonic() >= deadline:
                        raise Refused(408, "timeout") from None
                    if gone():
                        raise ConnectionError from None
                    raise
                if text:
                    found.append((start / pieces.RATE, end / pieces.RATE, text))
        return found


def libraries():
    """The engine's libraries that are in this process, the one for this
    processor among them."""
    with open("/proc/self/maps") as f:
        paths = {line.split(maxsplit=5)[-1].strip() for line in f}
    return sorted(p for p in paths if re.search(r"/lib(transcribe|ggml)[^/]*\.so", p))


def build_id(files, threads):
    """Changes whenever an answer can change: code, models, decoder, engine,
    the kind of processor it chose, threads."""
    digest = hashlib.sha256()
    for path in files:
        with open(path, "rb") as f:
            digest.update(hashlib.file_digest(f, "sha256").digest())
    digest.update(f"threads={threads}".encode())
    return "gigaam-multilingual-v2-e2e-rnnt-" + digest.hexdigest()[:12]


def parts(content_type, body):
    """The fields of a multipart/form-data body, as views into it."""
    header = email.message.Message()
    header["Content-Type"] = content_type
    boundary = header.get_param("boundary")
    if header.get_content_type() != "multipart/form-data" or not isinstance(boundary, str) \
            or not 0 < len(boundary) <= 200 or not boundary.isascii():
        raise Refused(400, "request")
    mark = b"--" + boundary.encode()
    view, fields = memoryview(body), {}
    at = body.find(mark)
    for _ in range(MAX_FIELDS + 1):
        if at < 0:
            break
        at += len(mark)
        if body.startswith(b"--", at):
            return fields
        head = body.find(b"\r\n\r\n", at, at + 4096)
        end = body.find(b"\r\n" + mark, head + 4)
        if head < 0 or end < 0:
            break
        name = re.search(rb'(?im)^content-disposition:[^\r\n]*?;\s*name="([^"\r\n]*)"', body[at:head])
        if not name:
            break
        fields[name.group(1).decode("latin-1")] = view[head + 4:end]
        at = end + 2
    raise Refused(400, "request")


def answer_of(response_format, seconds, found, build):
    text = " ".join(t for _, _, t in found)
    if response_format == "json":
        return {"text": text}
    # No "language": the model does not say which one it heard. No confidence
    # fields: the engine gives none for this model.
    return {"task": "transcribe", "duration": round(seconds, 3), "text": text, "build": build,
            "segments": [{"id": i, "start": round(s, 3), "end": round(e, 3), "text": t}
                         for i, (s, e, t) in enumerate(found)]}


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
    server_version = "gigaam-server"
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
        data = json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode()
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
        if int(value) > self.server.max_bytes:
            raise Refused(413, "too_large")
        return int(value)

    def drain(self):
        """A client that is still sending would lose the answer on close."""
        try:
            self.connection.shutdown(socket.SHUT_WR)
            left = 2 * self.server.max_bytes
            while left > 0:
                part = self.rfile.read1(65536)
                if not part:
                    break
                left -= len(part)
        except OSError:
            pass

    def gone(self):
        """True when the client has closed: its answer is wanted no more."""
        if not select.select([self.connection], [], [], 0)[0]:
            return False
        try:
            return self.connection.recv(1, socket.MSG_PEEK) == b""
        except OSError:
            return True

    def do_GET(self):
        if self.path != "/health":
            self.reply(404, {"error": "unknown"})
        elif self.server.engine is None:
            self.reply(503, {"error": "loading"})
        else:
            self.reply(200, {"status": "ok", "build": self.server.engine.build})

    def work(self, size):
        """One recording, from the body to the answer."""
        body = self.rfile.read(size)
        if len(body) != size:
            raise Refused(400, "request")
        self.read_whole = True
        fields = parts(self.headers.get("Content-Type", ""), body)
        wanted = bytes(fields.get("response_format", b"json")).decode("latin-1")
        language = bytes(fields.get("language", b"")).decode("latin-1").lower()
        if "file" not in fields or wanted not in ("json", "verbose_json"):
            raise Refused(400, "request")
        deadline = time.monotonic() + self.server.max_work_seconds
        # Removed with everything in it, also when something fails.
        with tempfile.TemporaryDirectory(prefix=TMP_PREFIX) as directory:
            source, pcm = Path(directory, "audio"), Path(directory, "pcm")
            source.write_bytes(fields["file"])
            del fields, body
            total = decode(self.server.ffmpeg, source, pcm, self.server.max_seconds, deadline - time.monotonic())
            source.unlink()
            found = self.server.engine.transcribe(pcm, total, language, deadline, self.gone)
        seconds = total / pieces.RATE
        return answer_of(wanted, seconds, found, self.server.engine.build), seconds, len(found)

    def do_POST(self):
        started = time.monotonic()
        size = count = seconds = 0
        status, body, headers = 500, {"error": "failed"}, ()
        held = self.read_whole = False
        try:
            if self.path != "/v1/audio/transcriptions":
                raise Refused(404, "unknown")
            size = self.length()
            if self.server.engine is None:
                raise Refused(503, "loading")
            # The place is taken before the body is read, to bound the memory.
            held = self.server.place.acquire(timeout=PLACE_WAIT)
            if not held:
                raise Refused(429, "busy")
            body, seconds, count = self.work(size)
            status = 200
        except Refused as refused:
            status, body = refused.status, {"error": refused.word}
            if status in (429, 503):
                headers = (("Retry-After", RETRY_AFTER),)
        except (TimeoutError, ConnectionError):  # the client is gone or too slow
            status = 0
        except Exception as error:  # the type only: a message can quote the recording
            print(f"error type={type(error).__name__}", file=sys.stderr, flush=True)
        finally:
            if held:
                self.server.place.release()
        self.close_connection = True
        if status:
            self.reply(status, body, headers)
            if not self.read_whole:
                self.drain()
        print(f"transcription status={status} bytes={size} seconds={seconds:.0f} pieces={count} "
              f"ms={(time.monotonic() - started) * 1000:.0f}", file=sys.stderr, flush=True)


class Connections(socketserver.ThreadingMixIn):
    daemon_threads = True

    def configure(self, ffmpeg="ffmpeg", max_bytes=32 << 20, max_seconds=7200, max_work_seconds=1800,
                  read_timeout=60):
        self.engine = None
        self.place = threading.Lock()
        self.open = threading.BoundedSemaphore(MAX_CONNECTIONS)
        self.ffmpeg = ffmpeg
        self.max_bytes, self.max_seconds = max_bytes, max_seconds
        self.max_work_seconds, self.read_timeout = max_work_seconds, read_timeout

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


def clean():
    """Removes what a run that was killed left behind."""
    for left in Path(tempfile.gettempdir()).glob(TMP_PREFIX + "*"):
        shutil.rmtree(left, ignore_errors=True)


def positive(text):
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("at least 1")
    return value


def main():
    parser = argparse.ArgumentParser(description="Speech to text with GigaAM Multilingual.")
    parser.add_argument("--model", default="/models/model.gguf", help="GigaAM, GGUF")
    parser.add_argument("--vad", default="/models/vad.bin", help="Silero VAD")
    parser.add_argument("--ffmpeg", default="/usr/local/bin/ffmpeg")
    parser.add_argument("--listen", default="127.0.0.1:8080", help="host:port or unix:/path")
    parser.add_argument("--threads", type=positive, default=4, help="processor threads")
    parser.add_argument("--max-bytes", type=positive, default=32 << 20, help="largest request")
    parser.add_argument("--max-seconds", type=positive, default=7200, help="longest recording")
    parser.add_argument("--max-work-seconds", type=positive, default=1800, help="longest work on one recording")
    parser.add_argument("--read-timeout", type=positive, default=60, help="seconds for a whole request to arrive")
    args = parser.parse_args()

    # The engine reads these: among them are switches that write what it hears
    # to files, or load code from another place.
    for name in list(os.environ):
        if name.startswith(("GGML_", "TRANSCRIBE_")) and name != "TRANSCRIBE_LIBRARY":
            del os.environ[name]
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    clean()
    with listen(args.listen) as server:
        server.configure(args.ffmpeg, args.max_bytes, args.max_seconds, args.max_work_seconds, args.read_timeout)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        server.engine = Engine(args.model, args.vad, args.threads, args.ffmpeg)
        print(f"ready build={server.engine.build} threads={args.threads}", file=sys.stderr, flush=True)
        try:
            threading.Event().wait()
        finally:
            clean()


if __name__ == "__main__":
    main()
