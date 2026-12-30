"""The server without the models: the cutting, the form, the decoder's limits
and what is answered and logged. Needs ffmpeg; smoke.sh runs it inside the
image."""

import contextlib
import http.client
import io
import json
import os
import shutil
import socket
import struct
import tempfile
import threading
import time
import unittest
from pathlib import Path

import pieces
import server

FFMPEG = os.environ.get("FFMPEG", "/usr/local/bin/ffmpeg")
RATE = pieces.RATE


def wav(seconds, rate=RATE, sample=0):
    data = struct.pack("<h", sample) * int(seconds * rate)
    return (b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt " +
            struct.pack("<IHHIIHH", 16, 1, 1, rate, 2 * rate, 2, 16) + b"data" + struct.pack("<I", len(data)) + data)


def form(data, name="audio.wav", **fields):
    out = b""
    for key, value in fields.items():
        out += f'--XyZ\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
    out += (b'--XyZ\r\nContent-Disposition: form-data; name="file"; filename="' + name.encode() +
            b'"\r\nContent-Type: application/octet-stream\r\n\r\n' + data + b"\r\n--XyZ--\r\n")
    return {"Content-Type": "multipart/form-data; boundary=XyZ"}, out


class Cut(unittest.TestCase):
    def detect_in(self, truth):
        """A detector that finds `truth`, as far as it is in the block."""
        def detect(block):
            first, last = block
            return [(max(s, first) - first, min(e, last) - first) for s, e in truth if e > first and s < last]
        return detect

    def test_the_blocks_lose_and_double_nothing(self):
        truth = [(10, 30), (40, 90), (95, 105), (180, 240), (390, 399)]
        read = lambda start, count: (start, start + count)
        for block, margin in ((100, 70), (130, 65), (1000, 70)):
            got = list(pieces.speech(400, read, self.detect_in(truth), block=block, margin=margin))
            self.assertEqual(got, truth, (block, margin))

    def test_speech_longer_than_a_block_goes_on(self):
        read = lambda start, count: (start, start + count)
        got = list(pieces.speech(250, read, self.detect_in([(0, 250)]), block=100, margin=20))
        self.assertEqual(got, [(0, 100), (100, 200), (200, 250)])

    def test_close_stretches_are_joined_while_they_fit(self):
        got = list(pieces.pack([(0, 10), (12, 20), (30, 35), (36, 60)], longest=40, gap=5))
        self.assertEqual(got, [(0, 20), (30, 60)])
        got = list(pieces.pack([(0, 30), (31, 50)], longest=40, gap=5))
        self.assertEqual(got, [(0, 30), (31, 50)])

    def test_a_piece_is_never_longer_than_the_model_takes(self):
        got = list(pieces.pack([(5, 100)], longest=40, gap=5))
        self.assertEqual(got, [(5, 45), (45, 85), (85, 100)])
        self.assertLess(pieces.MAX_PIECE, 25 * RATE)


class Form(unittest.TestCase):
    def test_fields_and_a_file_with_the_word_name_in_its_filename(self):
        headers, body = form(b"a\r\n--Xy\x00z\r\n", name="x; name=evil", language="nl")
        fields = server.parts(headers["Content-Type"], body)
        self.assertEqual(sorted(fields), ["file", "language"])
        self.assertEqual(bytes(fields["language"]), b"nl")
        self.assertEqual(bytes(fields["file"]), b"a\r\n--Xy\x00z\r\n")

    def test_a_body_that_is_cut_or_is_no_form(self):
        headers, body = form(b"abc")
        for content_type, part in ((headers["Content-Type"], body[:-12]), ("audio/wav", body),
                                   (headers["Content-Type"], b"")):
            with self.assertRaises(server.Refused) as caught:
                server.parts(content_type, part)
            self.assertEqual(caught.exception.status, 400)


class Decode(unittest.TestCase):
    def setUp(self):
        self.directory = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.directory)

    def decode(self, data, max_seconds=60):
        source = self.directory / "audio"
        source.write_bytes(data)
        return server.decode(FFMPEG, source, self.directory / "pcm", max_seconds, 30)

    def refused(self, data, status, **options):
        with self.assertRaises(server.Refused) as caught:
            self.decode(data, **options)
        self.assertEqual(caught.exception.status, status)

    def test_resampled_to_16_khz(self):
        self.assertEqual(self.decode(wav(2, rate=8000)), 2 * RATE)

    def test_no_list_of_other_files_or_addresses(self):
        other = self.directory / "other.wav"
        other.write_bytes(wav(1))
        for data in (f"#EXTM3U\n#EXTINF:1,\n{other}\n#EXT-X-ENDLIST\n",
                     f"ffconcat version 1.0\nfile '{other}'\n",
                     "c=IN IP4 127.0.0.1\nm=audio 5000 RTP/AVP 0\n"):
            self.refused(data.encode(), 415)

    def test_the_content_cannot_choose_another_reader(self):
        # The start says Ogg, so it is read as Ogg or not at all.
        self.refused(b"OggS" + wav(1), 400)

    def test_damaged_and_empty(self):
        self.refused(wav(1)[:20], 400)
        self.refused(wav(0), 400)
        self.refused(b"", 415)

    def test_too_long(self):
        self.refused(wav(11), 413, max_seconds=10)
        self.assertEqual(self.decode(wav(10), max_seconds=10), 10 * RATE)


class Fake:
    build = "fake-1"

    def __init__(self):
        self.found = [(0.0, 1.0, "private words"), (2.0, 2.5, "more")]
        self.fault = None
        self.asked = []
        self.wait = threading.Event()
        self.wait.set()

    def transcribe(self, pcm, total, language, deadline, gone):
        self.asked.append((total, language, Path(pcm).parent))
        self.wait.wait(30)
        if self.fault:
            raise self.fault
        return self.found


class Served(unittest.TestCase):
    def serve(self, **options):
        listening = server.listen("127.0.0.1:0")
        listening.configure(FFMPEG, **options)
        listening.engine = Fake()
        threading.Thread(target=listening.serve_forever, daemon=True).start()
        self.addCleanup(listening.server_close)
        self.addCleanup(listening.shutdown)
        return listening

    def ask(self, listening, method, path, headers=None, body=None):
        client = http.client.HTTPConnection("127.0.0.1", listening.server_address[1], timeout=30)
        self.addCleanup(client.close)
        client.request(method, path, body, headers or {})
        answer = client.getresponse()
        return answer.status, answer.getheader("Retry-After"), json.loads(answer.read())

    def post(self, listening, headers, body):
        return self.ask(listening, "POST", "/v1/audio/transcriptions", headers, body)

    def left(self):
        return list(Path(tempfile.gettempdir()).glob(server.TMP_PREFIX + "*"))

    def test_verbose_json_says_only_what_is_known(self):
        listening = self.serve()
        status, _, body = self.post(listening, *form(wav(3), response_format="verbose_json", language="NL",
                                                     temperature="0", model="any"))
        self.assertEqual(status, 200)
        self.assertEqual(body, {"task": "transcribe", "duration": 3.0, "text": "private words more", "build": "fake-1",
                                "segments": [{"id": 0, "start": 0.0, "end": 1.0, "text": "private words"},
                                             {"id": 1, "start": 2.0, "end": 2.5, "text": "more"}]})
        self.assertEqual(listening.engine.asked[0][:2], (3 * RATE, "nl"))

    def test_nothing_said_and_plain_json(self):
        listening = self.serve()
        listening.engine.found = []
        status, _, body = self.post(listening, *form(wav(1), response_format="verbose_json"))
        self.assertEqual((status, body["segments"], body["text"]), (200, [], ""))
        self.assertEqual(self.post(listening, *form(wav(1)))[2], {"text": ""})

    def test_one_recording_at_a_time(self):
        listening = self.serve()
        listening.engine.wait.clear()
        first = threading.Thread(target=self.post, args=(listening, *form(wav(1))))
        first.start()
        while not listening.engine.asked:
            time.sleep(0.01)
        headers, body = form(bytes(4 << 20))
        self.assertEqual(self.post(listening, headers, body), (429, "5", {"error": "busy"}))
        # One that comes just before the place is free waits for it.
        threading.Timer(0.5, listening.engine.wait.set).start()
        self.assertEqual(self.post(listening, *form(wav(1)))[0], 200)
        first.join(30)

    def test_nothing_of_the_recording_stays_or_is_logged_after_a_fault(self):
        listening = self.serve()
        listening.engine.fault = RuntimeError("private words")
        log = io.StringIO()
        with contextlib.redirect_stderr(log):
            answer = self.post(listening, *form(wav(1), name="secret-name.wav", response_format="verbose_json"))
            for _ in range(100):  # the line is written after the answer
                if "transcription status=500" in log.getvalue():
                    break
                time.sleep(0.02)
        self.assertEqual(answer, (500, None, {"error": "failed"}))
        directory = listening.engine.asked[0][2]
        self.assertFalse(directory.exists())
        self.assertEqual(self.left(), [])
        self.assertIn("error type=RuntimeError", log.getvalue())
        for word in ("private", "secret", str(directory)):
            self.assertNotIn(word, log.getvalue())

    def test_refusals(self):
        listening = self.serve(max_bytes=1 << 20, max_seconds=5)
        self.assertEqual(self.post(listening, *form(bytes(2 << 20)))[0], 413)
        self.assertEqual(self.post(listening, *form(wav(6)))[2], {"error": "too_long"})
        self.assertEqual(self.post(listening, *form(b"#EXTM3U\n"))[0], 415)
        self.assertEqual(self.post(listening, *form(wav(1), response_format="srt"))[0], 400)
        self.assertEqual(listening.engine.asked, [])
        self.assertEqual(self.left(), [])

    def test_a_client_that_closed_is_seen(self):
        listening = self.serve()
        seen = []

        def transcribe(pcm, total, language, deadline, gone):
            seen.append(gone())
            client.close()
            for _ in range(200):
                if gone():
                    break
                time.sleep(0.02)
            seen.append(gone())
            return []

        listening.engine.transcribe = transcribe
        headers, body = form(wav(1))
        client = socket.create_connection(("127.0.0.1", listening.server_address[1]), timeout=30)
        client.sendall((f"POST /v1/audio/transcriptions HTTP/1.1\r\nContent-Length: {len(body)}\r\n"
                        f"Content-Type: {headers['Content-Type']}\r\n\r\n").encode() + body)
        for _ in range(500):
            if len(seen) == 2:
                break
            time.sleep(0.02)
        self.assertEqual(seen, [False, True])

    def test_health(self):
        listening = self.serve()
        self.assertEqual(self.ask(listening, "GET", "/health")[2], {"status": "ok", "build": "fake-1"})
        listening.engine = None
        self.assertEqual(self.ask(listening, "GET", "/health")[::2], (503, {"error": "loading"}))
        self.assertEqual(self.post(listening, *form(wav(1)))[:2], (503, "5"))

    def test_a_slow_request_does_not_keep_the_place(self):
        listening = self.serve(read_timeout=1)
        with socket.create_connection(("127.0.0.1", listening.server_address[1]), timeout=30) as slow:
            slow.sendall(b"POST /v1/audio/transcriptions HTTP/1.1\r\nContent-Length: 100\r\n\r\nabc")
            while slow.recv(1000):  # until the server gives up
                pass
        self.assertTrue(listening.place.acquire(timeout=5))

    def test_what_a_killed_run_left_is_removed(self):
        left = Path(tempfile.mkdtemp(prefix=server.TMP_PREFIX))
        (left / "audio").write_bytes(b"x")
        server.clean()
        self.assertFalse(left.exists())


class Session:
    """Like the engine's: a run takes `seconds` unless it is stopped, and
    forgets a stop that came before it."""

    def __init__(self, seconds=0):
        self.asked, self.seconds = [], seconds
        self.stop = threading.Event()

    def run(self, pcm, language=None):
        self.stop.clear()
        self.asked.append((len(pcm) // 4, language))
        if self.stop.wait(self.seconds):
            raise RuntimeError("stopped")
        return type("Result", (), {"text": " words "})()

    def cancel(self):
        self.stop.set()


class Recognise(unittest.TestCase):
    def engine(self, found, session):
        engine = object.__new__(server.Engine)
        engine.languages, engine.session = frozenset({"nl"}), session
        engine.detect = lambda samples: found
        return engine

    def run_on(self, engine, language="", seconds=10, deadline=60, gone=lambda: False):
        with tempfile.NamedTemporaryFile() as pcm:
            pcm.write(bytes(4 * seconds * RATE))
            pcm.flush()
            return engine.transcribe(pcm.name, seconds * RATE, language, time.monotonic() + deadline, gone)

    def test_each_piece_with_its_time(self):
        engine = self.engine([(RATE, 2 * RATE), (5 * RATE, 8 * RATE)], Session())
        self.assertEqual(self.run_on(engine, "nl"), [(1.0, 2.0, "words"), (5.0, 8.0, "words")])
        self.assertEqual(engine.session.asked, [(RATE, "nl"), (3 * RATE, "nl")])

    def test_a_language_the_model_does_not_have_is_left_out(self):
        for language in ("auto", "ja", ""):
            engine = self.engine([(0, RATE)], Session())
            self.run_on(engine, language)
            self.assertEqual(engine.session.asked, [(RATE, None)])

    def test_silence_does_not_reach_the_model(self):
        engine = self.engine([], Session())
        self.assertEqual(self.run_on(engine), [])
        self.assertEqual(engine.session.asked, [])

    def test_time_is_over_and_the_client_is_gone(self):
        found = [(0, RATE), (5 * RATE, 6 * RATE)]
        engine = self.engine(found, Session(seconds=20))
        began = time.monotonic()
        with self.assertRaises(server.Refused) as caught:
            self.run_on(engine, deadline=0.3)
        self.assertEqual((caught.exception.status, len(engine.session.asked)), (408, 1))
        self.assertLess(time.monotonic() - began, 5)
        # The client closes while a piece is at work.
        engine = self.engine(found, Session(seconds=20))
        closed = time.monotonic() + 0.3
        began = time.monotonic()
        with self.assertRaises(ConnectionError):
            self.run_on(engine, gone=lambda: time.monotonic() > closed)
        self.assertEqual(len(engine.session.asked), 1)
        self.assertLess(time.monotonic() - began, 5)
        engine = self.engine(found, Session())
        with self.assertRaises(ConnectionError):
            self.run_on(engine, gone=lambda: True)
        self.assertEqual(engine.session.asked, [])


class Build(unittest.TestCase):
    def test_it_changes_with_a_file_and_with_the_threads(self):
        with tempfile.NamedTemporaryFile() as f:
            f.write(b"a")
            f.flush()
            first = server.build_id([f.name], 4)
            self.assertEqual(server.build_id([f.name], 4), first)
            self.assertNotEqual(server.build_id([f.name], 2), first)
            f.write(b"b")
            f.flush()
            self.assertNotEqual(server.build_id([f.name], 4), first)


if __name__ == "__main__":
    unittest.main()
