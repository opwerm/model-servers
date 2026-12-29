"""Starts the server with the image's model and asks it about a drawn page.

smoke.py SERVER.py
"""

import io
import json
import random
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

from PIL import Image, ImageDraw, ImageFont


def page():
    """A heading and two paragraphs of made-up words."""
    picture = Image.new("RGB", (1240, 1754), "white")
    draw = ImageDraw.Draw(picture)
    draw.text((120, 120), "A heading for a test page", "black", ImageFont.load_default(56))
    words = "the small river runs past an old mill where nobody grinds corn any more".split()
    rng = random.Random(1)
    for top in (280, 900):
        for line in range(12):
            text = " ".join(rng.choice(words) for _ in range(14))[:78]
            draw.text((120, top + 40 * line), text, "black", ImageFont.load_default(28))
    data = io.BytesIO()
    picture.save(data, "PNG")
    return data.getvalue()


def ask(url, body=None, headers=None):
    request = urllib.request.Request(url, data=body, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=300) as answer:
            return answer.status, json.load(answer)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)


def main():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    server = subprocess.Popen([sys.executable, sys.argv[1], "--listen", f"127.0.0.1:{port}"])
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
        assert status == 200 and health["build"].startswith("pp-doclayoutv4-"), "not healthy"

        status, answer = ask(url + "/v1/layout", page(), {"Content-Type": "image/png"})
        assert status == 200, f"status {status}"
        assert answer["build"] == health["build"]
        assert (answer["width"], answer["height"]) == (1240, 1754)
        labels = [piece["label"] for piece in answer["pieces"]]
        print("smoke: found", labels)
        assert "text" in labels, "no text found"
        for piece in answer["pieces"]:
            assert len(piece["aligns"]) == len(piece["boxes"]) - 1
            for x0, y0, x1, y1 in piece["boxes"]:
                assert 0 <= x0 < x1 <= 1240 and 0 <= y0 < y1 <= 1754
        tops = [piece["boxes"][0][1] for piece in answer["pieces"]]
        assert tops == sorted(tops), "not in reading order"

        assert ask(url + "/v1/layout", b"not a picture", {"Content-Type": "image/png"}) == (400, {"error": "picture"})
        assert ask(url + "/v1/layout", page()[:2000], {"Content-Type": "image/png"}) == (400, {"error": "picture"})
        assert server.poll() is None
    finally:
        server.terminate()
        server.wait(timeout=30)


main()
