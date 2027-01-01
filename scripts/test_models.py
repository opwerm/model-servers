#!/usr/bin/env python3
"""Tests of scripts/models.py with a local web server: no download, no Docker."""

import hashlib
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REVISION = "0123456789abcdef0123456789abcdef01234567"
BODY = bytes(range(256)) * 4096
SHA = hashlib.sha256(BODY).hexdigest()


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        server = self.server
        ranged = self.headers.get("Range")
        server.requests.append((self.path, ranged))
        start = int(ranged.removeprefix("bytes=").rstrip("-")) if ranged else 0
        body = server.body[start:]
        self.send_response(206 if ranged else 200)
        if ranged:
            self.send_header("Content-Range", f"bytes {start}-{len(server.body) - 1}/{len(server.body)}")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if server.cut:
            server.cut -= 1
            body = body[: len(body) // 2]
        self.wfile.write(body)
        self.close_connection = True

    def log_message(self, *args):
        pass


class Models(unittest.TestCase):
    def setUp(self):
        self.env = None
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.top = Path(temp.name)
        self.repo = self.top / "repo"
        self.out = self.top / "out"
        (self.repo / "models").mkdir(parents=True)
        (self.repo / "server").mkdir()
        (self.repo / "LICENCE.txt").write_text("the licence\n")

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.body, self.server.cut, self.server.requests = BODY, 0, []
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

        self.model = {
            "name": "test",
            "for": "tests",
            "boards": ["orin"],
            "servers": ["server"],
            "form": "as published",
            "licence": {"id": "MIT", "texts": ["LICENCE.txt"]},
            "source": {"repo": "maker/model", "revision": REVISION},
            "files": [{"path": "model.bin", "size": len(BODY), "sha256": SHA}],
            "pins": [{"dockerfile": "server/Dockerfile", "revision_arg": "REV", "sha256_arg": "SUM"}],
        }
        self.dockerfile(REVISION, SHA)
        self.write()

    def write(self):
        (self.repo / "models" / "models.json").write_text(json.dumps({"models": [self.model]}))

    def dockerfile(self, revision, sha):
        (self.repo / "server" / "Dockerfile").write_text(
            f"ARG REV={revision}\nARG SUM={sha}\n"
            'RUN curl "https://huggingface.co/maker/model/resolve/${REV}/model.bin"\n'
        )

    def tool(self, *command, retries=0):
        url = f"http://127.0.0.1:{self.server.server_address[1]}"
        return subprocess.run(
            [sys.executable, "-I", str(HERE / "models.py"), "--repo", str(self.repo), "--dir", str(self.out),
             "--url", url, "--retries", str(retries), *command],
            capture_output=True, text=True, timeout=60, env=self.env,
        )

    def files(self):
        return sorted(p.name for p in (self.out / "test").rglob("*") if p.is_file() and p.name != ".lock")

    def test_fetch_and_second_run(self):
        first = self.tool("get", "test")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.assertEqual(self.files(), ["LICENCE.txt", "SHA256SUMS", "model.bin"])
        self.assertEqual((self.out / "test" / "SHA256SUMS").read_text(), f"{SHA}  model.bin\n")
        self.assertEqual(self.server.requests, [(f"/maker/model/resolve/{REVISION}/model.bin", None)])
        second = self.tool("get", "test")
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertNotIn("fetching", second.stdout)
        self.assertEqual(len(self.server.requests), 1)

    def test_wrong_checksum_keeps_nothing(self):
        self.server.body = BODY[:-1] + b"x"
        result = self.tool("get", "test")
        self.assertEqual(result.returncode, 1)
        self.assertIn("SHA-256 is", result.stdout)
        self.assertEqual(self.files(), [])

    def test_longer_than_pinned(self):
        self.server.body = BODY + b"x"
        result = self.tool("get", "test")
        self.assertEqual(result.returncode, 1)
        self.assertIn("longer than", result.stdout)
        self.assertEqual(self.files(), [])

    def test_changed_file_is_fetched_again(self):
        self.assertEqual(self.tool("get", "test").returncode, 0)
        (self.out / "test" / "model.bin").write_bytes(b"changed")
        result = self.tool("get", "test")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.out / "test" / "model.bin").read_bytes(), BODY)

    def test_cut_download_resumes_on_next_run(self):
        self.server.cut = 1
        first = self.tool("get", "test")
        self.assertEqual(first.returncode, 1)
        self.assertIn("run again to resume", first.stdout)
        self.assertFalse((self.out / "test" / "model.bin").exists())
        second = self.tool("get", "test")
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertEqual(self.server.requests[-1][1], f"bytes={len(BODY) // 2}-")
        self.assertEqual((self.out / "test" / "model.bin").read_bytes(), BODY)

    def test_cut_download_resumes_in_one_run(self):
        self.server.cut = 1
        result = self.tool("get", "test", retries=1)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(self.server.requests), 2)

    def converted(self, made):
        """A converted model, with a stand-in for docker on PATH."""
        output = {"path": "model.gguf", "size": len(made), "sha256": hashlib.sha256(made).hexdigest()}
        del self.model["pins"]
        self.model["convert"] = {"recipe": "models/test", "source_dir": "in", "args": [], "output": output}
        self.write()
        (self.repo / "server" / "Dockerfile").unlink()
        docker = self.top / "bin" / "docker"
        docker.parent.mkdir()
        docker.write_text(
            f"#!{sys.executable}\n"
            "import sys\n"
            f"open({str(self.top / 'calls')!r}, 'a').write(sys.argv[1] + '\\n')\n"
            f"open({str(self.top / 'args')!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
            "if sys.argv[1] == 'run':\n"
            "    out = next(a for a in sys.argv if a.endswith(':/out'))[:-5]\n"
            "    name = sys.argv[sys.argv.index('--outfile') + 1].removeprefix('/out/')\n"
            "    open(f'{out}/{name}', 'wb').write(b'converted')\n"
        )
        docker.chmod(0o755)
        self.env = {**os.environ, "PATH": f"{docker.parent}{os.pathsep}{os.environ['PATH']}"}

    def test_conversion_and_second_run(self):
        self.converted(b"converted")
        first = self.tool("get", "test")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.assertEqual((self.out / "test" / "model.gguf").read_bytes(), b"converted")
        self.assertEqual(self.tool("get", "test").returncode, 0)
        self.assertEqual((self.top / "calls").read_text(), "buildx\nrun\n")
        self.assertEqual(len(self.server.requests), 1)
        run = (self.top / "args").read_text().splitlines()[1]
        self.assertIn("--network none", run)
        self.assertIn("--platform linux/amd64", run)
        self.assertIn(f"{self.out / 'test' / 'source'}:/work/in:ro", run)

    def test_conversion_with_another_result(self):
        self.converted(b"other one")  # of the same length as what is made
        result = self.tool("get", "test")
        self.assertEqual(result.returncode, 1)
        self.assertIn("differs from the list", result.stdout)
        self.assertFalse((self.out / "test" / "model.gguf").exists())
        self.assertTrue((self.out / "test" / "model.gguf.rejected").exists())

    def test_added_file_stops_the_conversion(self):
        self.converted(b"converted")
        (self.out / "test" / "source").mkdir(parents=True)
        (self.out / "test" / "source" / "added.py").write_text("")
        result = self.tool("get", "test")
        self.assertEqual(result.returncode, 1)
        self.assertIn("added.py", result.stdout)
        self.assertFalse((self.top / "calls").exists())

    def test_unknown_model(self):
        result = self.tool("get", "other")
        self.assertEqual(result.returncode, 1)
        self.assertIn("unknown model: other", result.stderr)
        self.assertEqual(self.server.requests, [])
        self.assertFalse(self.out.exists())

    def test_folder_inside_the_repository(self):
        self.out = self.repo / "out"
        result = self.tool("get", "test")
        self.assertEqual(result.returncode, 1)
        self.assertIn("inside the repository", result.stderr)

    def test_check_passes(self):
        result = self.tool("check")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_list_differs_from_dockerfile(self):
        for revision, sha, arg in (("f" * 40, SHA, "REV"), (REVISION, "f" * 64, "SUM")):
            self.dockerfile(revision, sha)
            result = self.tool("check")
            self.assertEqual(result.returncode, 1)
            self.assertIn(f"server/Dockerfile has {arg}=", result.stdout)

    def test_download_that_is_not_listed(self):
        del self.model["pins"]
        self.write()
        result = self.tool("check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("which no model of the list pins", result.stdout)

    def refused(self, words):
        self.write()
        result = self.tool("check")
        self.assertEqual(result.returncode, 1, words)
        self.assertIn(words, result.stdout)

    def test_paths_stay_inside(self):
        self.model["files"][0]["path"] = "../x"
        self.refused("../x: not a path inside the folder")
        self.model["files"][0]["path"] = "model.bin"
        for key in ("texts", "notice"):
            licence = self.model["licence"]
            self.model["licence"] = {**licence, key: ["../x"] if key == "texts" else "/x"}
            self.refused("not a path inside its folder")
            self.model["licence"] = licence
        for key in ("recipe", "source_dir"):
            self.model["convert"] = {"recipe": "models/test", "source_dir": "in", "args": [], key: "../x",
                                     "output": {"path": "model.gguf", "size": 1, "sha256": SHA}}
            self.refused("../x: not a path inside its folder")

    def test_no_code_and_no_pickle_for_a_converter(self):
        self.model["convert"] = {"recipe": "models/test", "source_dir": "in", "args": [],
                                 "output": {"path": "model.gguf", "size": 1, "sha256": SHA}}
        for path in ("a.py", "sub/b.PY", "c.pt", "d.pth", "e.pkl", "pytorch_model.bin", "pytorch_model-1.bin"):
            self.model["files"][0]["path"] = path
            self.refused(f"{path}: a converted model takes no code and no pickle")
        for path in ("sentencepiece.bpe.model", "other.bin"):
            self.model["files"][0]["path"] = path
            self.write()
            self.assertNotIn("no code", self.tool("check").stdout)

    def test_short_revision(self):
        self.model["source"]["revision"] = REVISION[:8]
        self.write()
        result = self.tool("check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("not a full commit", result.stdout)


if __name__ == "__main__":
    unittest.main()
