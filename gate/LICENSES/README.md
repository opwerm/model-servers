# Licences of what is in the model-gate image

The texts are in `/licenses` in the image. Those of code that is compiled or
downloaded during the build are taken from it then, so they are not files of
this directory.

| what | licence | text in `/licenses` |
|---|---|---|
| the files of this repository (Dockerfile, the start program, chart, documents) | MIT | `model-servers-MIT.txt` |
| **NVIDIA's `libcudart`, `libcublas`, `libcublasLt`** | **NVIDIA CUDA Toolkit EULA, not open source** | `NVIDIA.md`, `NVIDIA-CUDA-EULA.txt` |
| llama-swap, built from the unchanged source of its release, without its web page | MIT | `llama-swap-MIT.txt` |
| the Go modules inside llama-swap, and the code from [kelindar/event](https://github.com/kelindar/event) in its source | each its own | `llama-swap-third-party.txt` |
| the Go standard library and runtime inside llama-swap and gate-start | BSD 3-clause | `Go-BSD-3-Clause.txt` |
| llama.cpp with ggml (`llama-server`), built from the unchanged commit | MIT | `llama.cpp-MIT.txt` |
| code of others inside `llama-server` | MIT and others | `llama-server-third-party.txt` |
| whisper.cpp with ggml (`whisper-server`), changed by two patches, `require-gpu.patch` and `uploads.patch` of `whisper/` | MIT | `whisper.cpp-MIT.txt`, `whisper-server-third-party.txt` |
| `ffmpeg`, built from the unchanged FFmpeg release, one build for `whisper-server` and one for gigaam-server (`/opt/gigaam/ffmpeg`) | LGPL 2.1 or later | `FFmpeg-LGPL-2.1.txt`, `FFmpeg-LICENSE.md` |
| gigaam-server, this repository's program | MIT | `model-servers-MIT.txt` |
| transcribe.cpp with ggml, miniz and other code (`/opt/transcribe`) | MIT and others | `transcribe.cpp-MIT.txt`, `ggml-MIT.txt`, `miniz-MIT.txt`, `GigaAM-MIT.txt`, `tinyBLAS-MIT.txt`, `yarn-MIT.txt`, `Sleef-BSL-1.0.txt`, `Arm-optimized-routines-MIT.txt`, `Unicode-3.0.txt` |
| NVIDIA's Thrust, CUB and libcu++ (CCCL), compiled into the programs that run on CUDA | Apache 2.0, BSD 3-clause, Apache 2.0 with the LLVM exception | `CCCL-LICENSE.txt` |
| the voice detector Silero VAD (`/opt/gigaam/vad.bin`) | MIT | `Silero-VAD-MIT.txt` |
| Debian 13 and its packages, among them Python and glibc (LGPL) | each package's own | `/usr/share/doc/*/copyright` |

`whisper-server`, its `ffmpeg`, the three NVIDIA libraries and their texts come
from the released whisper-server image of this repository; gigaam-server, its
`ffmpeg`, the voice detector and their texts from the released
gigaam-server-cuda image. Two texts come with them that are about models that
are not here, `Whisper-model-OpenAI-MIT.txt` and `GigaAM-MIT.txt`: **this image
holds no model but the voice detector.**

llama-swap's own release binaries carry a web page made of JavaScript packages.
The binary here is built without it (the build tags `embed_ui` and `embed_src`
are not set), so none of them is in the image.

## Sources

The `source` target of `gate/Dockerfile` gives the FFmpeg source tarball, the
Debian source package of **every** Debian package in the image, GPL and LGPL
ones among them, in the version that the image holds, and of the sources that
Debian names as built into one of them (`Built-Using`), and the recipe
(Dockerfiles, scripts). A release carries them as files beside it (the Debian
ones in `debian-sources.tar`, listed in its `debian/packages.list`), and the
recipes of the two released images that the `ffmpeg` binaries come from. FFmpeg
and whisper-server link glibc dynamically, so you can replace it, and you can
put your own binary over `/usr/local/bin/ffmpeg` or `/opt/gigaam/ffmpeg` in an
image of your own.
