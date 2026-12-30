"""The server without the models: the cutting, the form, the decoder's limits
and what is answered and logged. Needs ffmpeg; smoke.sh runs it inside the
image."""

import array
import contextlib
import http.client
import io
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

import pieces
import server

FFMPEG = os.environ.get("FFMPEG", "/usr/local/bin/ffmpeg")
# The recordings that make-audio.sh made.
AUDIO = Path(os.environ.get("AUDIO", "/smoke/audio"))
RATE = pieces.RATE


def zero_times(webm, copies):
    """The clusters of a WebM, `copies` times, every one saying time zero."""
    cluster = b"\x1f\x43\xb6\x75"
    start = webm.find(cluster)
    head, body = webm[:start], bytearray(webm[start:])
    index = body.find(b"\x1c\x53\xbb\x6b")  # the seek index, after the clusters
    if index > 0:
        del body[index:]
    at = body.find(cluster)
    while at >= 0:
        stamp = body.find(b"\xe7", at + 4, at + 20)
        length = body[stamp + 1] & 0x7F
        body[stamp + 2:stamp + 2 + length] = bytes(length)
        at = body.find(cluster, at + 4)
    segment = head.find(b"\x18\x53\x80\x67")  # its size becomes "unknown"
    head = head[:segment + 4] + b"\x01\xff\xff\xff\xff\xff\xff\xff" + head[segment + 12:]
    return head + bytes(body) * copies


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

    def test_times_that_are_all_wrong_do_not_fill_the_disk(self):
        self.refused(zero_times((AUDIO / "quiet.webm").read_bytes(), 10), 413, max_seconds=10)
        # The limit, and what the decoder had on its way: not the 600 s.
        self.assertLess((self.directory / "pcm").stat().st_size, 30 * RATE * 4)

    def test_a_flac_or_mp4_that_is_cut_is_refused(self):
        for name in ("en.flac", "fast.mp4"):
            data = (AUDIO / name).read_bytes()
            self.assertGreater(self.decode(data), 2 * RATE, name)
            self.refused(data[:len(data) // 2], 400)

    def test_honest_flac_files_are_read_whole(self):
        data = (AUDIO / "en.flac").read_bytes()
        whole = self.decode(data)
        for tail in (b"TAG" + bytes(125), bytes(4096), b"not audio " * 4):
            self.assertEqual(self.decode(data + tail), whole, tail[:3])
        # A total of 0: the writer did not know it.
        unknown = data[:21] + bytes([data[21] & 0xF0]) + bytes(4) + data[26:]
        self.assertEqual(self.decode(unknown), whole)
        # A header that says a little more than there is, less than a block.
        block = int.from_bytes(data[10:12], "big")
        packed = int.from_bytes(data[18:26], "big")
        for more, ok in ((block // 2, True), (2 * block, False)):
            said = data[:18] + (packed + more).to_bytes(8, "big") + data[26:]
            if ok:
                self.assertEqual(self.decode(said), whole)
            else:
                self.refused(said, 400)

    def test_honest_wav_files_are_read(self):
        data = wav(2)
        sound = data[44:]
        for length, body in ((0, sound), (len(sound) + 1, sound + b"\0\0"), (0xFFFFFFFF, sound),
                             (len(sound) + 1000, sound)):
            made = data[:40] + struct.pack("<I", length) + body
            self.assertEqual(self.decode(made), 2 * RATE, length)
        for tail in (b"x", b"TAG" + bytes(125)):
            self.assertGreaterEqual(self.decode(data + tail), 2 * RATE)
        # A cut one gives its sound up to the cut.
        self.assertEqual(self.decode(data[:44 + len(sound) // 2]), RATE)

    def test_an_mp3_cut_out_of_a_longer_one_is_read(self):
        data = (AUDIO / "en.mp3").read_bytes()
        for start in (1001, 4097, 7777):
            self.assertGreater(self.decode(data[start:]), RATE, start)
        self.assertGreater(self.decode((AUDIO / "cover.mp3").read_bytes()), 2 * RATE)

    def test_glued_and_padded_mp3_are_read_whole(self):
        one = (AUDIO / "en.mp3").read_bytes()
        both = one + (AUDIO / "ru.mp3").read_bytes()
        for data in (both, both + bytes(1000), both + b"not audio " * 50):
            self.assertGreater(self.decode(data), 1.5 * self.decode(one))

    def test_numbers_that_are_no_sound(self):
        for value in (float("nan"), float("inf"), -float("inf")):
            data = struct.pack("<f", value) * RATE
            header = struct.pack("<IHHIIHH", 16, 3, 1, RATE, 4 * RATE, 4, 32)
            self.refused(b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt " + header + b"data" +
                         struct.pack("<I", len(data)) + data, 400)


class Fake:
    build = "fake-1"

    def __init__(self):
        self.found = [(0.0, 1.0, "private words"), (2.0, 2.5, "more")]
        self.unread = []
        self.fault = None
        self.asked = []
        self.wait = threading.Event()
        self.wait.set()

    def transcribe(self, pcm, total, language, deadline, gone):
        self.asked.append((total, language, Path(pcm).parent))
        self.wait.wait(30)
        if self.fault:
            raise self.fault
        return self.found, self.unread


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
                                             {"id": 1, "start": 2.0, "end": 2.5, "text": "more"}],
                                "unread": []})
        self.assertEqual(listening.engine.asked[0][:2], (3 * RATE, "nl"))

    def test_nothing_said_and_plain_json(self):
        listening = self.serve()
        listening.engine.found = []
        listening.engine.unread = [(0.25, 0.75)]
        status, _, body = self.post(listening, *form(wav(1), response_format="verbose_json"))
        self.assertEqual((status, body["segments"], body["text"]), (200, [], ""))
        self.assertEqual(body["unread"], [{"start": 0.25, "end": 0.75}])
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
            return [], []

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

    def test_a_length_that_is_no_number(self):
        listening = self.serve()
        for length in ("9" * 5000, "-1", "1e3", "5\r\nContent-Length: 6"):
            with socket.create_connection(("127.0.0.1", listening.server_address[1]), timeout=30) as client:
                client.sendall(f"POST /v1/audio/transcriptions HTTP/1.1\r\nContent-Length: {length}\r\n\r\n".encode())
                self.assertEqual(client.recv(100).split()[1], b"400", length[:20])

    def test_health_beside_idle_connections(self):
        listening = self.serve()
        idle = [socket.create_connection(("127.0.0.1", listening.server_address[1]), timeout=30)
                for _ in range(server.MAX_CONNECTIONS)]
        for client in idle:
            self.addCleanup(client.close)
        for _ in range(3):
            self.assertEqual(self.ask(listening, "GET", "/health")[0], 200)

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
        self.assertEqual(self.run_on(engine, "nl"), ([(1.0, 2.0, "words"), (5.0, 8.0, "words")], []))
        self.assertEqual(engine.session.asked, [(RATE, "nl"), (3 * RATE, "nl")])

    def test_a_language_the_model_does_not_have_is_left_out(self):
        for language in ("auto", "ja", ""):
            engine = self.engine([(0, RATE)], Session())
            self.run_on(engine, language)
            self.assertEqual(engine.session.asked, [(RATE, None)])

    def test_silence_does_not_reach_the_model(self):
        engine = self.engine([], Session())
        self.assertEqual(self.run_on(engine), ([], []))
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


class Thin:
    """Like the engine where it fails: nothing, or `little`, for a piece
    longer than `most` seconds, and for one that holds a sample of 1; else a
    word for each second."""

    def __init__(self, most, little=""):
        self.most, self.little, self.asked = most, little, []

    def run(self, pcm, language=None):
        values = array.array("f", pcm)
        seconds = len(values) / RATE
        self.asked.append(seconds)
        if seconds > self.most or 1.0 in values:
            text = self.little
        else:
            text = " ".join(f"word{i}" for i in range(round(seconds)))
        return type("Result", (), {"text": text})()

    def cancel(self):
        pass


class Again(unittest.TestCase):
    """A piece that gave too little text is read again in parts."""

    engine = Recognise.engine

    def read_it(self, session, seconds=20, marked=()):
        engine = self.engine([(0, seconds * RATE)], session)
        values = array.array("f", bytes(4 * seconds * RATE))
        for second in marked:
            values[int(second * RATE)] = 1.0
        with tempfile.NamedTemporaryFile() as pcm:
            pcm.write(values.tobytes())
            pcm.flush()
            return engine.transcribe(pcm.name, seconds * RATE, "", time.monotonic() + 60, lambda: False)

    def test_empty_above_a_length(self):
        session = Thin(most=6)
        found, unread = self.read_it(session)
        self.assertEqual(unread, [])
        self.assertEqual((found[0][0], found[-1][1]), (0.0, 20.0))
        self.assertEqual([e for _, e, _ in found[:-1]], [s for s, _, _ in found[1:]])
        self.assertAlmostEqual(sum(len(t.split()) for _, _, t in found), 20, delta=2)

    def test_far_too_little_text_counts_as_empty(self):
        found, _ = self.read_it(Thin(most=12, little="a word"))
        self.assertGreater(len(found), 1)

    def test_the_longer_reading_is_kept(self):
        # Thin, but every part reads as nothing: the whole stays.
        class Whole(Thin):
            def run(self, pcm, language=None):
                return type("Result", (), {"text": "all there is" if len(pcm) == 4 * 8 * RATE else ""})()

        found, unread = self.read_it(Whole(most=0), seconds=8)
        self.assertEqual((found, unread), ([(0.0, 8.0, "all there is")], []))

    def test_what_stays_empty_is_named(self):
        session = Thin(most=0)
        self.assertEqual(self.read_it(session), ([], [(0.0, 20.0)]))
        self.assertLess(min(session.asked), 4)
        self.assertLess(len(session.asked), 32)
        # A part with no text beside parts with text.
        found, unread = self.read_it(Thin(most=6), marked=[1])
        self.assertTrue(found)
        self.assertEqual(len(unread), 1)
        self.assertTrue(unread[0][0] <= 1 < unread[0][1] < 6, unread)

    def parts_say(self, said, whole=""):
        """An 8 s piece that reads as `whole`, and each of its parts as `said`."""
        class Loop(Thin):
            def run(self, pcm, language=None):
                return type("Result", (), {"text": whole if len(pcm) == 4 * 8 * RATE else said})()

        return self.read_it(Loop(most=0), seconds=8)

    def test_words_that_people_repeat_are_kept(self):
        for said, whole in (("no no no no", ""), ("no no", ""), ("no no no no", "Yes."),
                            ("yeah " * 7, ""), ("yeah " * 8 + "no", "")):
            found, unread = self.parts_say(said, whole)
            self.assertEqual(({t for _, _, t in found}, unread), ({said.strip()}, []), (said, whole))

    def test_a_reading_of_one_word_over_and_over_is_not_taken(self):
        for said in ("yeah " * 8, "Yeah, yeah. " * 6):
            self.assertEqual(self.parts_say(said), ([], [(0.0, 8.0)]), said)
            self.assertEqual(self.parts_say(said, "Yes."), ([(0.0, 8.0, "Yes.")], []), said)

    def pieces_of(self, session, spans, deadline=60):
        engine = self.engine([(a * RATE, b * RATE) for a, b in spans], session)
        with tempfile.NamedTemporaryFile() as pcm:
            pcm.write(bytes(4 * 40 * RATE))
            pcm.flush()
            return engine.transcribe(pcm.name, 40 * RATE, "", time.monotonic() + deadline, lambda: False)

    def test_every_piece_once_first_then_the_emptiest(self):
        class Order(Thin):
            def run(self, pcm, language=None):
                self.asked.append(len(pcm) / 4 / RATE)
                return type("Result", (), {"text": "a few words" if self.asked[-1] > 15 else ""})()

        session = Order(most=0)
        self.pieces_of(session, [(0, 20), (22, 30)])
        self.assertEqual(session.asked[:2], [20, 8])
        self.assertLess(session.asked[2], 5)  # the empty one, of 8 s

    def test_no_time_for_second_readings_is_no_error(self):
        class Slow(Thin):
            def run(self, pcm, language=None):
                self.stop.clear()
                self.asked.append(len(pcm) / 4 / RATE)
                if len(self.asked) > 3 and self.stop.wait(20):
                    raise RuntimeError("stopped")
                return type("Result", (), {"text": {1: "", 2: "kept", 3: "thin"}.get(len(self.asked), "")})()

            def cancel(self):
                self.stop.set()

        session = Slow(most=0)
        session.stop = threading.Event()
        began = time.monotonic()
        found, unread = self.pieces_of(session, [(0, 10), (12, 13), (15, 25)], deadline=1)
        self.assertLess(time.monotonic() - began, 1)
        self.assertEqual(found, [(12.0, 13.0, "kept"), (15.0, 25.0, "thin")])
        self.assertEqual(unread, [(0.0, 10.0)])
        self.assertEqual(len(session.asked), 4)

    def test_the_cut_is_at_the_quietest_place_near_the_middle(self):
        values = array.array("f", [0.5]) * (12 * RATE)
        values[int(1 * RATE):int(1.5 * RATE)] = array.array("f", bytes(2 * RATE))  # quieter, far from the middle
        values[int(7 * RATE):int(7.1 * RATE)] = array.array("f", [0.01]) * (RATE // 10)
        self.assertAlmostEqual(pieces.quietest(values.tobytes()) / RATE, 7.05, delta=0.02)


class Command(unittest.TestCase):
    """What the decoder and the engine are started with."""

    def test_the_decoder_is_bounded(self):
        seen = []

        def run(command, **kwargs):
            seen.append(command)
            return subprocess.CompletedProcess(command, 1)

        with tempfile.TemporaryDirectory() as directory, unittest.mock.patch("subprocess.run", run):
            source = Path(directory, "audio")
            source.write_bytes(wav(1))
            with self.assertRaises(server.Refused):
                server.decode(FFMPEG, source, Path(directory, "pcm"), 60, 30)
        before, after = seen[0][:seen[0].index("-i")], seen[0][seen[0].index("-i"):]
        for option, value in (("-t", "61"), ("-protocol_whitelist", "file"), ("-max_alloc", str(1 << 28))):
            self.assertIn(option, before)
            self.assertEqual(before[before.index(option) + 1], value)
        self.assertEqual(after[after.index("-fs") + 1], str(61 * RATE * 4))

    def test_the_engine_reads_no_switches_from_outside(self):
        seen = {}

        def engine(*args):
            seen.update(os.environ)
            raise LookupError

        outside = {"GGML_BACKEND_PATH": "x", "TRANSCRIBE_DUMP_DIR": "x", "TRANSCRIBE_LIBRARY": "kept"}
        with unittest.mock.patch.dict(os.environ, outside), unittest.mock.patch.object(server, "Engine", engine), \
                unittest.mock.patch.object(server, "listen"), unittest.mock.patch("signal.signal"), \
                unittest.mock.patch("sys.argv", ["server.py"]), self.assertRaises(LookupError):
            server.main()
        self.assertEqual({k: v for k, v in seen.items() if k in outside}, {"TRANSCRIBE_LIBRARY": "kept"})

    def test_the_detector_cuts_at_the_longest_piece(self):
        engine = object.__new__(server.Engine)
        engine.vad = unittest.mock.Mock()
        engine.vad.run.return_value.segments = []
        engine.detect(b"")
        self.assertEqual(engine.vad.run.call_args.kwargs["max_speech_ms"], 24000)


class Build(unittest.TestCase):
    def test_it_changes_with_a_library_of_the_engine(self):
        with tempfile.TemporaryDirectory() as directory:
            files = [Path(directory, name) for name in ("model", "vad", "ffmpeg", "library")]
            for file in files:
                file.write_bytes(b"a")
            with unittest.mock.patch.dict(sys.modules, {"transcribe_cpp": unittest.mock.MagicMock()}), \
                    unittest.mock.patch.object(server, "libraries", lambda: [str(files[3])]):
                first = server.Engine(*files[:2], 4, files[2]).build
                files[3].write_bytes(b"b")
                self.assertNotEqual(server.Engine(*files[:2], 4, files[2]).build, first)

    def test_the_libraries_of_this_process_are_found(self):
        maps = "7f00-7f01 r-xp 0 08:01 1 /opt/x/libggml-cpu-zen4.so\n7f01-7f02 r-xp 0 08:01 2 /lib/libc.so.6\n"
        with unittest.mock.patch("builtins.open", unittest.mock.mock_open(read_data=maps)):
            self.assertEqual(server.libraries(), ["/opt/x/libggml-cpu-zen4.so"])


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
