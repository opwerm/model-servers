#!/usr/bin/env python3
"""Tests of scripts/package_models.py with made-up small files and a local stand-in registry."""

import hashlib
import http.server
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REVISION = "0123456789abcdef0123456789abcdef01234567"
COMMIT = "89abcdef0123456789abcdef0123456789abcdef"
ORIGINAL = b"the maker's weights" * 100
MADE = b"converted weights" * 100


def entry(path, data):
    return {"path": path, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}


class Registry(http.server.BaseHTTPRequestHandler):
    """Anonymous token, manifests and blobs; a blob redirects, as ghcr.io does."""

    def do_GET(self):
        server = self.server
        server.requests.append((self.path, self.headers.get("Authorization")))
        if self.path.startswith("/token?"):
            return self.reply(200, b'{"token": "anonymous"}')
        kind, _, what = self.path.rpartition("/")
        if kind.endswith("/manifests"):
            body = server.tags.get(what)
        elif kind.endswith("/blobs"):
            self.send_response(307)
            self.send_header("Location", f"http://localhost:{server.server_address[1]}/storage/{what}")
            self.end_headers()
            return None
        else:
            body = server.blobs.get(what)
        return self.reply(200, body) if body is not None else self.reply(404, b"")

    def reply(self, code, body):
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class Packages(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.top = Path(temp.name)
        self.repo = self.top / "repo"
        self.models = self.top / "models"
        (self.repo / "models" / "test").mkdir(parents=True)
        (self.repo / "models" / "test" / "Dockerfile").write_text(f"ARG TOOL_COMMIT={COMMIT}\n")
        (self.repo / "LICENCE.txt").write_text("the licence\n")
        (self.repo / "NOTICE.maker").write_text("the maker's notice\n")
        (self.models / "test" / "source").mkdir(parents=True)
        (self.models / "test" / "source" / "model.safetensors").write_bytes(ORIGINAL)
        (self.models / "test" / "model.gguf").write_bytes(MADE)
        self.model = {
            "name": "test",
            "for": "tests",
            "boards": ["orin"],
            "servers": ["gate"],
            "form": "converted here",
            "licence": {"id": "Apache-2.0", "texts": ["LICENCE.txt"], "notice": "NOTICE.maker"},
            "source": {"repo": "maker/model", "revision": REVISION},
            "files": [entry("model.safetensors", ORIGINAL)],
            "convert": {"recipe": "models/test", "source_dir": "in", "args": [], "output": entry("model.gguf", MADE)},
            "package": {"version": "2.0", "precision": "q8_0", "maker": "Maker", "tool": f"tool at commit {COMMIT}",
                        "change": "quantised", "source_release": 1},
            "notes": ["a made-up note"],
        }
        self.write()

    def write(self):
        (self.repo / "models" / "models.json").write_text(json.dumps({"models": [self.model]}))

    def tool(self, *command, script="package_models.py"):
        return subprocess.run(
            [sys.executable, "-I", str(HERE / script), "--repo", str(self.repo), *command],
            capture_output=True, text=True, timeout=60,
        )

    def build(self, kind="model", out="layout", source="sha256:" + "a" * 64):
        release = "v2.0-q8_0-r1" if kind == "model" else "v2.0-source-r1"
        result = self.tool("build", f"models/test/{release}", "--dir", str(self.models), "--out", str(self.top / out),
                           "--commit", COMMIT, "--source-digest", source, "--notes", str(self.top / "notes.md"))
        if result.returncode:
            return result, None, None
        digest = result.stdout.strip()
        blobs = self.top / out / "blobs" / "sha256"
        for blob in blobs.iterdir():
            self.assertEqual(hashlib.sha256(blob.read_bytes()).hexdigest(), blob.name)
        return result, digest, json.loads((blobs / digest.removeprefix("sha256:")).read_bytes())

    def layers(self, manifest, out="layout"):
        blobs = self.top / out / "blobs" / "sha256"
        return {v["annotations"]["org.opencontainers.image.title"]: (blobs / v["digest"][7:]).read_bytes()
                for v in manifest["layers"]}

    def test_converted_package(self):
        result, digest, manifest = self.build()
        self.assertEqual(result.returncode, 0, result.stderr)
        layers = self.layers(manifest)
        self.assertEqual(list(layers), ["model.gguf", "LICENCE.txt", "NOTICE.maker", "NOTICE.md", "SHA256SUMS"])
        self.assertEqual(manifest["layers"][0]["digest"], "sha256:" + entry("", MADE)["sha256"])
        self.assertEqual(manifest["artifactType"], "application/vnd.opwerm.model.v1")
        self.assertEqual(manifest["config"]["mediaType"], "application/vnd.oci.empty.v1+json")
        self.assertEqual(manifest["annotations"]["org.opwerm.model.origin"], "converted")
        self.assertEqual(manifest["annotations"]["org.opwerm.model.source-package"], "sha256:" + "a" * 64)
        notice = layers["NOTICE.md"].decode()
        for words in ("Converted by opwerm", f"tool at commit {COMMIT}", "model.gguf is not a file of the maker",
                      "quantised", "A model by Maker", "Apache-2.0", REVISION, "a made-up note",
                      "ghcr.io/opwerm/models/test@sha256:" + "a" * 64):
            self.assertIn(words, notice)
        sums = layers["SHA256SUMS"].decode()
        for title, data in layers.items():
            if title != "SHA256SUMS":
                self.assertIn(f"{hashlib.sha256(data).hexdigest()}  {title}\n", sums)
        index = json.loads((self.top / "layout" / "index.json").read_text())
        self.assertEqual(index["manifests"][0]["digest"], digest)
        self.assertIn(digest, (self.top / "notes.md").read_text())

    def test_second_run_is_identical(self):
        first = self.build()[1]
        second = self.build(out="again")[1]
        self.assertEqual(first, second)
        self.assertEqual((self.top / "layout" / "index.json").read_bytes(), (self.top / "again" / "index.json").read_bytes())

    def test_source_package(self):
        result, _, manifest = self.build("source")
        self.assertEqual(result.returncode, 0, result.stderr)
        layers = self.layers(manifest)
        self.assertEqual(layers["model.safetensors"], ORIGINAL)
        self.assertNotIn("model.gguf", layers)
        self.assertEqual(manifest["annotations"]["org.opwerm.model.origin"], "copy")
        self.assertNotIn("org.opwerm.model.source-package", manifest["annotations"])
        self.assertIn("Unchanged copy from https://huggingface.co/maker/model", layers["NOTICE.md"].decode())

    def test_converted_needs_its_source(self):
        result = self.build(source="")[0]
        self.assertEqual(result.returncode, 1)
        self.assertIn("--source-digest", result.stderr)

    def test_changed_file_is_refused(self):
        (self.models / "test" / "model.gguf").write_bytes(MADE[:-1] + b"x")
        result = self.build()[0]
        self.assertEqual(result.returncode, 1)
        self.assertIn("not the file of the list", result.stderr)

    def test_tag(self):
        result = self.tool("tag", "models/test/v2.0-q8_0-r3")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("kind=model\nrelease=v2.0-q8_0-r3\nconverted=true\nsource_tag=models/test/v2.0-source-r1\n",
                      result.stdout)
        result = self.tool("tag", "models/test/v2.0-source-r2")
        self.assertIn("kind=source\nrelease=v2.0-source-r2\nconverted=false\n", result.stdout)
        result = self.tool("tag", "--model", "test")
        self.assertIn("tag=models/test/v2.0-q8_0-r1\n", result.stdout)
        for tag in ("models/test/v2.0-q8_0-r0", "models/test/2.0-q8_0-r1", "models/test/v2.1-q8_0-r1",
                    "models/test/v2.0-q4_0-r1", "models/other/v2.0-q8_0-r1", "models/test/v2.0-q8_0-r1\nx=y"):
            result = self.tool("tag", tag)
            self.assertEqual((result.returncode, result.stdout), (1, ""), tag)

    def test_no_source_tag_for_a_copy(self):
        del self.model["convert"]
        self.write()
        self.assertEqual(self.tool("tag", "models/test/v2.0-source-r1").returncode, 1)

    def test_check(self):
        self.assertEqual(self.tool("check", script="models.py").returncode, 0)
        good = dict(self.model["package"])
        for key, value, words in (("version", "2..0", "version"), ("version", "V2", "version"),
                                  ("precision", "source", "precision"), ("precision", "q8-0", "precision"),
                                  ("maker", "", "no maker"), ("source_release", 0, "source_release"),
                                  ("tool", "tool at commit " + "f" * 40, "does not have the commit")):
            self.model["package"] = {**good, key: value}
            self.write()
            result = self.tool("check", script="models.py")
            self.assertEqual(result.returncode, 1, f"{key}={value}")
            self.assertIn(words, result.stdout)

    def registry(self, out, release):
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Registry)
        blobs = {f"sha256:{p.name}": p.read_bytes() for p in (self.top / out / "blobs" / "sha256").iterdir()}
        index = json.loads((self.top / out / "index.json").read_text())
        server.blobs, server.requests = blobs, []
        server.tags = {release: blobs[index["manifests"][0]["digest"]]}
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server, f"http://127.0.0.1:{server.server_address[1]}"

    def test_published_source(self):
        digest = self.build("source")[1]
        server, url = self.registry("layout", "v2.0-source-r1")
        result = self.tool("--registry", url, "source-digest", "models/test/v2.0-source-r1")
        self.assertEqual((result.returncode, result.stdout.strip()), (0, digest), result.stderr)
        result = self.tool("--registry", url, "source-digest", "models/test/v2.0-source-r2")
        self.assertEqual(result.returncode, 1)
        self.assertIn("HTTP 404", result.stderr)

    def test_verify(self):
        digest = self.build()[1]
        server, url = self.registry("layout", "v2.0-q8_0-r1")
        command = ("--registry", url, "verify", "models/test/v2.0-q8_0-r1")
        result = self.tool(*command, digest)
        self.assertEqual(result.returncode, 0, result.stderr)
        storage = [auth for path, auth in server.requests if path.startswith("/storage/")]
        self.assertEqual(storage, [None] * 5)
        self.assertEqual(self.tool(*command, "sha256:" + "0" * 64).returncode, 1)
        server.blobs["sha256:" + entry("", MADE)["sha256"]] = b"other"
        result = self.tool(*command, digest)
        self.assertEqual(result.returncode, 1)
        self.assertIn("other bytes", result.stderr)

    def test_source_only_fetches_and_converts_nothing(self):
        result = subprocess.run(
            [sys.executable, "-I", str(HERE / "models.py"), "--repo", str(self.repo), "--dir", str(self.models),
             "--url", "http://127.0.0.1:1", "--retries", "0", "get", "--source-only", "test"],
            capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("convert", result.stdout)
        self.assertTrue((self.models / "test" / "LICENCE.txt").is_file())
        self.assertFalse((self.models / "test" / "SHA256SUMS").exists())


if __name__ == "__main__":
    unittest.main()
