# Licences of what is in the whisper-server image

| what | licence | text |
|---|---|---|
| the files of this repository (Dockerfile, chart, scripts, documents) | MIT | `model-servers-MIT.txt` in the image, [LICENSE](../../LICENSE) in the repository |
| **NVIDIA's `libcudart`, `libcublas`, `libcublasLt`** | **NVIDIA CUDA Toolkit EULA, not open source** | [NVIDIA.md](NVIDIA.md); the EULA is `/licenses/NVIDIA-CUDA-EULA.txt` in the image, also on [NVIDIA's site](https://docs.nvidia.com/cuda/eula/index.html) |
| `ffmpeg`, built from the unchanged FFmpeg release | LGPL 2.1 or later | [FFmpeg-LGPL-2.1.txt](FFmpeg-LGPL-2.1.txt), [FFmpeg-LICENSE.md](FFmpeg-LICENSE.md) |
| whisper.cpp with ggml (`whisper-server`), **changed here** by two patches, [require-gpu.patch](../require-gpu.patch) and [uploads.patch](../uploads.patch) | MIT | [whisper.cpp-MIT.txt](whisper.cpp-MIT.txt) |
| code of others inside `whisper-server` (cpp-httplib, nlohmann/json, miniaudio, stb_vorbis) | MIT and others | [whisper-server-third-party.txt](whisper-server-third-party.txt) |
| Thrust, headers of NVIDIA's CCCL compiled into `whisper-server` | Apache 2.0 (parts: Boost 1.0, BSD) | `CCCL-LICENSE.txt` in the image |
| CUB, the same | BSD 3-Clause | `CCCL-LICENSE.txt` in the image |
| libcu++, the same | Apache 2.0 with the LLVM exception | `CCCL-LICENSE.txt` in the image |
| the speech model, Whisper large-v3-turbo (OpenAI), converted by ggml | MIT | [Whisper-model-OpenAI-MIT.txt](Whisper-model-OpenAI-MIT.txt) |
| the voice activity model, Silero VAD | MIT | [Silero-VAD-MIT.txt](Silero-VAD-MIT.txt) |
| Debian 13 and its packages, among them glibc (LGPL) | each package's own | `/usr/share/doc/*/copyright` in the image |

## Sources

Every release carries, as files beside it: the FFmpeg source tarball, the recipe
(Dockerfile with the `configure` line, scripts), and `debian-sources.tar`: the
Debian source package of **every** Debian package in the image, GPL and LGPL
ones among them, in the version that the image holds, and of the sources that
Debian names as built into one of them (`Built-Using`) (the `source` target of
the Dockerfile,
[`scripts/debian-sources.sh`](../../scripts/debian-sources.sh)). Its
`debian/packages.list` names them.

FFmpeg and whisper-server link glibc dynamically, so you can replace it. To
build your own FFmpeg, change the `ffmpeg` stage of `whisper/Dockerfile`, or put
your binary over `/usr/local/bin/ffmpeg` in an image of your own.
