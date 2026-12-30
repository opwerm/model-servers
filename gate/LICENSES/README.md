# Licences of what is in the model-gate image

The texts are in `/licenses` in the image. Those of code that is compiled or
downloaded during the build are taken from it then, so they are not files of
this directory.

| what | licence | text in `/licenses` |
|---|---|---|
| the files of this repository (Dockerfile, the start program, chart, documents) | MIT | `model-servers-MIT.txt` |
| **NVIDIA's `libcudart`, `libcublas`, `libcublasLt`** | **NVIDIA CUDA Toolkit EULA, not open source** | `NVIDIA.md`, `NVIDIA-CUDA-EULA.txt` |
| llama-swap, the release binary, unchanged | MIT | `llama-swap-MIT.txt` |
| the Go modules inside llama-swap | each its own | `llama-swap-third-party.txt` |
| the Go standard library and runtime inside llama-swap and gate-start | BSD 3-clause | `Go-BSD-3-Clause.txt` |
| llama.cpp with ggml (`llama-server`), built from the unchanged commit | MIT | `llama.cpp-MIT.txt` |
| code of others inside `llama-server` | MIT and others | `llama-server-third-party.txt` |
| whisper.cpp with ggml (`whisper-server`), changed by one patch | MIT | `whisper.cpp-MIT.txt`, `whisper-server-third-party.txt` |
| `ffmpeg`, built from the unchanged FFmpeg release | LGPL 2.1 or later | `FFmpeg-LGPL-2.1.txt`, `FFmpeg-LICENSE.md` |
| Debian 13 and its packages, among them glibc (LGPL) | each package's own | `/usr/share/doc/*/copyright` |

`whisper-server`, `ffmpeg`, the three NVIDIA libraries and their texts come
from the released whisper-server image of this repository. Two texts come with
them that are about models, `Whisper-model-OpenAI-MIT.txt` and
`Silero-VAD-MIT.txt`: **this image holds no model.**

Not collected: the licence texts of the JavaScript packages inside the web page
that llama-swap carries in its binary.

## Sources of the LGPL parts

The `source` target of `gate/Dockerfile` gives the FFmpeg source tarball, the
source of the Debian glibc package of the base image, and the recipe
(Dockerfiles, scripts). A release must carry them as files beside it. FFmpeg and
whisper-server link glibc dynamically, so you can replace it, and you can put
your own binary over `/usr/local/bin/ffmpeg` in an image of your own.
