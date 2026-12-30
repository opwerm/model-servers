"""Starts the server with the image's models and asks it about speech made by
make-audio.sh.

smoke.py SERVER.py AUDIO-DIR
"""

import contextlib
import difflib
import json
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path


def ask(url, data=None, name="audio.wav", **fields):
    body, headers = None, {}
    if data is not None:
        body = b"".join(f'--XyZ\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
                        for k, v in fields.items())
        body += (f'--XyZ\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n\r\n'.encode() +
                 data + b"\r\n--XyZ--\r\n")
        headers = {"Content-Type": "multipart/form-data; boundary=XyZ"}
    request = urllib.request.Request(url, data=body, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=3600) as answer:
            return answer.status, json.load(answer)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)


def resident(pid, field):
    for line in Path(f"/proc/{pid}/status").read_text().splitlines():
        if line.startswith(field + ":"):
            return int(line.split()[1]) // 1024
    return 0


def main():
    program, audio = sys.argv[1], Path(sys.argv[2])
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    log = tempfile.TemporaryFile("w+")
    started = time.monotonic()
    server = subprocess.Popen([sys.executable, program, "--listen", f"127.0.0.1:{port}"], stderr=log)

    def transcribe(file, **fields):
        status, body = ask(url + "/v1/audio/transcriptions", (audio / file).read_bytes(), name=file,
                           response_format="verbose_json", **fields)
        assert status == 200, f"{file}: status {status} {body}"
        assert "language" not in body and body["build"] == health["build"]
        last = 0.0
        for segment in body["segments"]:
            assert last <= segment["start"] < segment["end"] <= body["duration"] + 0.001, f"{file}: times {segment}"
            assert segment["end"] - segment["start"] <= 25 and segment["text"]
            assert "avg_logprob" not in segment and "no_speech_prob" not in segment
            last = segment["end"]
        return body

    try:
        for _ in range(600):
            assert server.poll() is None, "the server ended"
            try:
                status, health = ask(url + "/health")
            except urllib.error.URLError:
                status = 0
            if status == 200:
                break
            time.sleep(0.5)
        assert status == 200 and health["build"].startswith("gigaam-multilingual-v2-e2e-rnnt-"), "not healthy"
        print(f"smoke: ready in {time.monotonic() - started:.1f} s, {resident(server.pid, 'VmRSS')} MiB")

        for file, words in (("en.wav", ("weather", "river", "breakfast")), ("ru.wav", ("погода", "реку"))):
            text = transcribe(file)["text"]
            print(f"smoke: {file}: {text}")
            for word in words:
                assert word in text.lower(), f"{file}: no '{word}'"
        for extension in ("ogg", "mp3", "flac", "mp4", "webm"):
            text = transcribe(f"en.{extension}", language="en")["text"]
            assert "river" in text.lower(), f"{extension}: {text}"

        # Two MP3s glued together, also with zeros or junk after them.
        both = (audio / "en.mp3").read_bytes() + (audio / "ru.mp3").read_bytes()
        for tail in (b"", bytes(1000), b"not audio " * 50):
            status, body = ask(url + "/v1/audio/transcriptions", both + tail, response_format="json")
            assert status == 200, f"glued mp3: status {status} {body}"
            for word in ("river", "реку"):
                assert word in body["text"].lower(), f"glued mp3: no '{word}': {body['text']}"

        first = transcribe("en.ogg", language="auto")
        assert transcribe("en.ogg", language="auto") == first, "another answer to the same recording"
        assert transcribe("en.ogg", language="ja")["segments"], "a language the model does not have"

        assert transcribe("silence.wav")["segments"] == [], "text in silence"
        assert transcribe("silence.wav")["text"] == ""

        began = time.monotonic()
        body = transcribe("long.ogg")
        took = time.monotonic() - began
        seconds = int((audio / "long.seconds").read_text())
        segments = body["segments"]
        text = body["text"].lower()
        print(f"smoke: {seconds} s of audio in {took:.1f} s, {len(segments)} segments, "
              f"peak {resident(server.pid, 'VmHWM')} MiB")
        assert abs(body["duration"] - seconds) < 1
        assert len(segments) >= seconds // 25, "not cut into pieces"
        assert segments[-1]["end"] > seconds - 30, "the end is missing"
        # Every round of the recording, about 16 s, has both sentences.
        assert text.count("river") >= seconds // 25 and text.count("реку") >= seconds // 25, "speech is missing"

        began = time.monotonic()
        body = transcribe("nopause.ogg")
        took = time.monotonic() - began
        said = re.findall(r"[a-z]+", (audio / "nopause.txt").read_text().lower())
        heard = re.findall(r"[a-z]+", body["text"].lower())
        matched = sum(m.size for m in difflib.SequenceMatcher(None, said, heard, autojunk=False).get_matching_blocks())
        print(f"smoke: {body['duration']:.0f} s without a pause in {took:.1f} s: {matched} of {len(said)} words, "
              f"{len(body['segments'])} segments, {len(body['unread'])} unread")
        assert matched >= 0.95 * len(said), "speech is lost"

        url_post = url + "/v1/audio/transcriptions"
        assert ask(url_post, b"RIFF\x00\x00\x00\x00WAVEgarbage", response_format="json") == (400, {"error": "audio"})
        assert ask(url_post, b"#EXTM3U\n/etc/passwd\n", response_format="json") == (415, {"error": "audio"})
        assert list(Path(tempfile.gettempdir()).glob("gigaam-*")) == [], "temporary files are left"
        assert server.poll() is None

        # Told to stop while a recording is at work: it ends at once and clean.
        def cut_off():
            with contextlib.suppress(Exception):
                ask(url_post, (audio / "nopause.ogg").read_bytes(), response_format="json")

        long = threading.Thread(target=cut_off, daemon=True)
        long.start()
        time.sleep(3)
        assert long.is_alive(), "nothing was at work"
        server.terminate()
        assert server.wait(timeout=20) == 0, f"ended with {server.returncode}"
        assert list(Path(tempfile.gettempdir()).glob("gigaam-*")) == [], "temporary files are left"
    finally:
        server.terminate()
        server.wait(timeout=60)
        log.seek(0)
        lines = log.read()
        print(lines, end="")
    for word in ("river", "погода", "en.wav", "long.ogg", "passwd", "Traceback"):
        assert word not in lines, f"'{word}' in the log"


main()
