#!/usr/bin/env python3
"""gigaam-server with the model's encoder on an NVIDIA GPU: the start command of
the gigaam-server-cuda image. The server is server.py, with its options, its
pieces and its guard; only the engine differs. The voice detector stays on the
processor.

It never goes to the processor instead: without a CUDA device the server does
not start, and after an error of the engine it answers with an error and ends,
so that it is started again. An error inside CUDA itself ends the process at
once, in ggml.
"""

import os
import sys

import pieces
import server

EXIT_AFTER_ERROR = 70


def refuse(why):
    raise SystemExit(f"gigaam-server: cannot run on CUDA, and does not run on the processor instead: {why}")


def nvidia_libraries():
    """NVIDIA's libraries that are in this process, without the node's driver."""
    with open("/proc/self/maps") as f:
        paths = {line.split(maxsplit=5)[-1].strip() for line in f}
    return sorted(p for p in paths if "/libcudart." in p or "/libcublas" in p)


class Failed(Exception):
    """The engine failed earlier; what it holds is not trusted."""


class Watched:
    """The engine's session. An error of a run is noted here, where it cannot be
    taken for a time that is over or for a client that has gone."""

    def __init__(self, session, engine, harmless):
        self.session, self.engine, self.harmless = session, engine, harmless

    def run(self, *args, **kwargs):
        try:
            return self.session.run(*args, **kwargs)
        except self.harmless:
            raise
        except Exception:
            self.engine.failed = True
            raise

    def cancel(self):
        self.session.cancel()


class CudaEngine(server.Engine):
    """server.Engine with the model on CUDA. It sets the same attributes."""

    def __init__(self, model, vad, threads, ffmpeg):
        try:
            import transcribe_cpp  # fails here without the node's driver

            transcribe_cpp.set_log_callback(None)
            if not any(device.kind == "cuda" for device in transcribe_cpp.backends()):
                refuse("the engine has no CUDA device (no GPU, no access to it, or built without CUDA)")
            self.model = transcribe_cpp.Model(model, backend="cuda")
            # What was loaded, not what was asked for.
            kind, backend = self.model.device.kind, self.model.backend
        except Exception as error:  # at start: nothing of a recording is here
            refuse(f"{type(error).__name__}: {error}")
        if kind != "cuda" or not backend.lower().startswith("cuda"):
            refuse(f"the model was loaded on {backend!r}, a device of kind {kind!r}")
        print(f"gigaam-server: the model is on {backend} ({self.model.device.description})",
              file=sys.stderr, flush=True)
        self.failed = False
        self.detector = transcribe_cpp.Model(vad, backend="cpu")
        # What a run can end with that says nothing about the GPU.
        harmless = (transcribe_cpp.Aborted, transcribe_cpp.OutputTruncated,
                    transcribe_cpp.InputTooShort, transcribe_cpp.InputTooLong)
        self.session = Watched(self.model.session(n_threads=threads), self, harmless)
        self.vad = self.detector.vad_session(n_threads=1)
        self.languages = frozenset(self.model.capabilities.languages)
        name, digest = server.build_id(
            [server.__file__, __file__, pieces.__file__, model, vad, ffmpeg]
            + server.libraries() + nvidia_libraries(), threads).rsplit("-", 1)
        self.build = f"{name}-cuda-{digest}"

    def transcribe(self, *args, **kwargs):
        if self.failed:
            raise Failed
        result = super().transcribe(*args, **kwargs)
        if self.failed:  # a second reading that was cut off by the time
            raise Failed
        return result


class Handler(server.Handler):
    def do_POST(self):
        try:
            super().do_POST()  # the answer is sent in here
        finally:
            if getattr(self.server.engine, "failed", False):
                print("gigaam-server: the engine failed on CUDA: stop, to be started again",
                      file=sys.stderr, flush=True)
                server.clean()
                os._exit(EXIT_AFTER_ERROR)


def main():
    server.Engine = CudaEngine
    server.Handler = Handler
    server.main()


if __name__ == "__main__":
    main()
