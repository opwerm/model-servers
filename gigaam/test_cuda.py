"""cuda.py without a GPU and without the engine: a fake one stands for it.
What it refuses at start, what it calls its answers, and how it ends after an
error. smoke-cuda.sh runs it inside the gigaam-server-cuda image."""

import http.client
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import unittest.mock
from pathlib import Path

import cuda
import server
import test

RATE = server.pieces.RATE


class Error(Exception):
    pass


class Aborted(Error):
    pass


class Truncated(Error):
    pass


class TooShort(Error):
    pass


class TooLong(Error):
    pass


def fake(devices=("cuda", "cpu"), kind="cuda", backend="CUDA0", load_error=None, run=None):
    """transcribe_cpp as far as the server uses it, and what was asked of it."""
    asked = []

    class Session:
        def run(self, pcm, language=None):
            if run:
                return run()
            return types.SimpleNamespace(text="words " * 20)

        def cancel(self):
            pass

    class Model:
        def __init__(self, path, backend="auto"):
            asked.append(backend)
            if load_error and backend == "cuda":
                raise load_error
            on = backend if backend == "cpu" else actual_kind
            self.device = types.SimpleNamespace(kind=on, description="a fake GPU")
            self.backend = "CPU" if backend == "cpu" else actual_backend
            self.capabilities = types.SimpleNamespace(languages=["en", "ru"])

        def session(self, n_threads):
            return Session()

        def vad_session(self, n_threads):
            found = types.SimpleNamespace(segments=[types.SimpleNamespace(start_sample=0, end_sample=RATE)])
            return types.SimpleNamespace(run=lambda samples, **options: found)

    actual_kind, actual_backend = kind, backend
    module = types.SimpleNamespace(
        Model=Model, set_log_callback=lambda handler: None,
        backends=lambda: [types.SimpleNamespace(kind=k) for k in devices],
        Aborted=Aborted, OutputTruncated=Truncated, InputTooShort=TooShort, InputTooLong=TooLong)
    return module, asked


class Files(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.files = [Path(directory.name, name) for name in ("model", "vad", "ffmpeg")]
        for file in self.files:
            file.write_bytes(b"a")

    def engine(self, module, kind=cuda.CudaEngine):
        model, vad, ffmpeg = self.files
        with unittest.mock.patch.dict(sys.modules, {"transcribe_cpp": module}), \
                unittest.mock.patch.object(server, "libraries", lambda: []), \
                unittest.mock.patch.object(cuda, "nvidia_libraries", lambda: []):
            return kind(model, vad, 4, ffmpeg)


class Start(Files):
    def refused(self, module, why):
        with self.assertRaises(SystemExit) as caught:
            self.engine(module)
        # A text, so the exit status is 1 and the text goes to stderr.
        self.assertIsInstance(caught.exception.code, str)
        self.assertIn("cannot run on CUDA", caught.exception.code)
        self.assertIn(why, caught.exception.code)

    def test_the_model_on_cuda_and_the_detector_on_the_processor(self):
        module, asked = fake()
        self.engine(module)
        self.assertEqual(asked, ["cuda", "cpu"])

    def test_no_engine_without_the_driver(self):
        with unittest.mock.patch.dict(sys.modules, {"transcribe_cpp": None}), \
                self.assertRaises(SystemExit) as caught:
            cuda.CudaEngine(*self.files[:2], 4, self.files[2])
        self.assertIn("cannot run on CUDA", caught.exception.code)

    def test_no_cuda_device_and_an_engine_without_cuda(self):
        module, asked = fake(devices=("cpu",))
        self.refused(module, "no CUDA device")
        self.assertEqual(asked, [])

    def test_the_engine_refuses_the_model(self):
        self.refused(fake(load_error=Error("backend requested but not available"))[0], "not available")

    def test_a_model_on_another_backend_than_asked_is_refused(self):
        self.refused(fake(kind="cpu", backend="CPU")[0], "'CPU'")
        self.refused(fake(kind="cpu", backend="CUDA0")[0], "'cpu'")
        self.refused(fake(kind="cuda", backend="Vulkan0")[0], "'Vulkan0'")


class Build(Files):
    def test_it_names_the_backend_and_the_processor_one_does_not(self):
        module = fake()[0]
        on_cuda = self.engine(module).build
        on_cpu = self.engine(module, server.Engine).build
        self.assertRegex(on_cuda, r"^gigaam-multilingual-v2-e2e-rnnt-cuda-[0-9a-f]{12}$")
        self.assertRegex(on_cpu, r"^gigaam-multilingual-v2-e2e-rnnt-[0-9a-f]{12}$")
        self.assertNotEqual(on_cuda.rsplit("-", 1)[1], on_cpu.rsplit("-", 1)[1])

    def test_it_has_what_the_processor_engine_has(self):
        module = fake()[0]
        self.assertEqual(set(vars(self.engine(module))) - {"failed", "failed_by"},
                         set(vars(self.engine(module, server.Engine))))


class Switch(unittest.TestCase):
    def test_the_same_server_with_this_engine(self):
        with unittest.mock.patch.object(server, "Engine"), unittest.mock.patch.object(server, "Handler"), \
                unittest.mock.patch.object(server, "main") as main:
            cuda.main()
            self.assertIs(server.Engine, cuda.CudaEngine)
            self.assertIs(server.Handler, cuda.Handler)
            main.assert_called_once_with()


class Failure(Files):
    """One recording against a server whose engine does what `run` says."""

    def serve(self, run, work_seconds=60):
        engine = self.engine(fake(run=run)[0])
        served = server.TCPServer(("127.0.0.1", 0), cuda.Handler)
        served.configure(test.FFMPEG, max_work_seconds=work_seconds)
        served.engine = engine
        threading.Thread(target=served.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(served.server_close)
        self.addCleanup(served.shutdown)

        ended = []

        def decode(ffmpeg, source, target, max_seconds, timeout):
            target.write_bytes(bytes(4 * RATE))
            return RATE

        def post():
            connection = http.client.HTTPConnection("127.0.0.1", served.server_address[1], timeout=30)
            headers, body = test.form(b"sound", response_format="json")
            connection.request("POST", "/v1/audio/transcriptions", body, headers)
            answer = connection.getresponse()
            return answer.status, json.loads(answer.read())

        with unittest.mock.patch.object(server, "decode", decode), \
                unittest.mock.patch.object(server, "clean"), \
                unittest.mock.patch("os._exit", ended.append):
            answers = [post()]
            for _ in range(100):
                if ended or not engine.failed:
                    break
                time.sleep(0.01)
        return answers[0], ended, engine

    def test_an_error_is_answered_and_the_server_ends(self):
        def run():
            raise Error("out of memory")

        answer, ended, engine = self.serve(run)
        self.assertEqual(answer, (500, {"error": "failed"}))
        self.assertEqual(ended, [cuda.EXIT_AFTER_ERROR])
        with self.assertRaises(server.Refused) as caught:  # nothing more on this engine
            engine.transcribe(None, 0, "", 0, lambda: False)
        self.assertEqual(caught.exception.status, 503)

    def test_an_error_after_the_time_is_over_still_ends_it(self):
        def run():
            time.sleep(0.3)
            raise Error("late and broken")

        answer, ended, _ = self.serve(run, work_seconds=0.2)
        self.assertEqual(answer, (500, {"error": "failed"}))  # not the recording's 408
        self.assertEqual(ended, [cuda.EXIT_AFTER_ERROR])

    def test_a_stopped_run_and_a_good_one_do_not_end_it(self):
        def stopped():
            time.sleep(0.3)
            raise Aborted

        answer, ended, _ = self.serve(stopped, work_seconds=0.2)
        self.assertEqual((answer[0], ended), (408, []))
        answer, ended, _ = self.serve(None)
        self.assertEqual((answer[0], ended), (200, []))


def child(mode, directory):
    """The server with the real end of the process, in a process of its own. Its
    engine fails at the first recording; with mode "large" at the second, after
    an answer of 16 MiB."""
    runs = []

    def run():
        runs.append(1)
        if mode == "large" and len(runs) == 1:
            return types.SimpleNamespace(text="w" * (16 << 20))
        print("failing", file=sys.stderr, flush=True)
        raise Error("out of memory")

    def decode(ffmpeg, source, target, max_seconds, timeout):
        target.write_bytes(bytes(4 * RATE))
        return RATE

    files = [Path(directory, name) for name in ("model", "vad", "ffmpeg")]
    for file in files:
        file.write_bytes(b"a")
    module = fake(run=run)[0]
    with unittest.mock.patch.dict(sys.modules, {"transcribe_cpp": module}), \
            unittest.mock.patch.object(server, "libraries", lambda: []), \
            unittest.mock.patch.object(cuda, "nvidia_libraries", lambda: []):
        engine = cuda.CudaEngine(files[0], files[1], 4, files[2])
    server.decode = decode
    if mode == "slow":  # time between the error and its answer
        leave = tempfile.TemporaryDirectory.__exit__
        tempfile.TemporaryDirectory.__exit__ = lambda *args: (time.sleep(1), leave(*args))[1]
    served = server.TCPServer(("127.0.0.1", 0), cuda.Handler)
    served.configure(test.FFMPEG)
    served.engine = engine
    print(served.server_address[1], file=sys.stderr, flush=True)
    served.serve_forever(0.05)


class End(unittest.TestCase):
    """What other clients see while the server ends after an error. The server is
    a process of its own, and it really ends."""

    def start(self, mode):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        # Its own TMPDIR: at its end the server removes what it finds there.
        environment = dict(os.environ, TMPDIR=directory.name, PYTHONPATH=os.pathsep.join(sys.path))
        process = subprocess.Popen(
            [sys.executable, "-B", "-c",f"import test_cuda; test_cuda.child({mode!r}, {directory.name!r})"],
            env=environment, stderr=subprocess.PIPE, text=True)
        self.addCleanup(process.stderr.close)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        for line in process.stderr:
            if line.strip().isdigit():
                return process, int(line)
        self.fail("the server did not start")

    def ask(self, port, method="POST", path="/v1/audio/transcriptions", small=False):
        """Sends a request and returns the socket, to be read with `answer`."""
        headers, body = test.form(b"sound", response_format="json") if method == "POST" else ({}, b"")
        client = socket.socket()
        self.addCleanup(client.close)
        if small:  # a reader that takes little: the server has to wait for it
            client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        client.settimeout(30)
        client.connect(("127.0.0.1", port))
        lines = [f"{method} {path} HTTP/1.1", "Host: x", f"Content-Length: {len(body)}"]
        lines += [f"{name}: {value}" for name, value in headers.items() if name.lower() != "content-length"]
        client.sendall("\r\n".join(lines).encode() + b"\r\n\r\n" + body)
        return client

    def answer(self, client):
        """The status, and the body if all of it arrived."""
        response = http.client.HTTPResponse(client)
        try:
            response.begin()
            return response.status, response.read()
        except (OSError, http.client.HTTPException) as error:
            return type(error).__name__, b""
        finally:  # as a client does: the server reads until it has closed
            response.close()
            client.close()

    def wait_for(self, process, text):
        for line in process.stderr:
            if text in line:
                return
        self.fail(f"no {text!r} in the log")

    def test_other_requests_do_not_end_it_before_the_failed_one_is_answered(self):
        process, port = self.start("slow")
        first = self.ask(port)
        self.wait_for(process, "failing")
        wrong = self.answer(self.ask(port, path="/x"))[0]
        health = self.answer(self.ask(port, "GET", "/health"))[0]
        third = self.answer(self.ask(port))[0]
        self.assertEqual((wrong, health, third), (404, 503, 503))
        self.assertEqual(self.answer(first), (500, b'{"error":"failed"}'))
        self.assertEqual(process.wait(20), cuda.EXIT_AFTER_ERROR)

    def test_a_client_that_has_gone_does_not_hold_the_end_back(self):
        process, port = self.start("slow")
        first = self.ask(port)
        self.wait_for(process, "failing")
        first.close()
        self.assertEqual(process.wait(15), cuda.EXIT_AFTER_ERROR)

    def test_an_answer_that_is_still_being_read_is_not_cut(self):
        process, port = self.start("large")
        large = self.ask(port, small=True)
        self.assertTrue(large.recv(1, socket.MSG_PEEK))  # it is being sent
        failed = self.ask(port)
        self.assertEqual(self.answer(failed)[0], 500)
        health = self.answer(self.ask(port, "GET", "/health"))[0]
        third = self.answer(self.ask(port))[0]
        self.assertEqual((health, third), (503, 503))
        time.sleep(1)
        self.assertIsNone(process.poll(), "it ended with an answer under way")
        status, body = self.answer(large)
        self.assertEqual((status, len(body)), (200, len('{"text":""}') + (16 << 20)))
        self.assertEqual(process.wait(20), cuda.EXIT_AFTER_ERROR)


if __name__ == "__main__":
    unittest.main()
