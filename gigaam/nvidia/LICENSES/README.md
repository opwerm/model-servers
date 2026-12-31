# Licences of what is in the gigaam-server-cuda image

**Not all of it is open source:** three libraries of NVIDIA are not, see
[NVIDIA.md](NVIDIA.md). The rest is that of the processor image,
[`gigaam/LICENSES/`](../../LICENSES/README.md) in the repository; the image has
those texts in `/licenses` beside these. The model's licence is the same, and a
release carries the same kinds of sources as said there: FFmpeg's, the recipe
and those of every Debian package in this image.

| what | licence | text |
|---|---|---|
| **NVIDIA's `libcudart`, `libcublas`, `libcublasLt`** | **NVIDIA CUDA Toolkit EULA, not open source** | [NVIDIA.md](NVIDIA.md); the EULA is `/licenses/NVIDIA-CUDA-EULA.txt` in the image, also on [NVIDIA's site](https://docs.nvidia.com/cuda/eula/index.html) |
| the files of this repository (Dockerfile, chart, `server.py`, `cuda.py`, `pieces.py`, scripts, documents) | MIT | `model-servers-MIT.txt` |
| `ffmpeg`, built from the unchanged FFmpeg release | LGPL 2.1 or later | `FFmpeg-LGPL-2.1.txt`, `FFmpeg-LICENSE.md` |
| transcribe.cpp with its ggml, unchanged, the CUDA backend among it, and the code of others in them | MIT, BSL 1.0, Unicode License v3 | as in the processor image |
| Thrust, headers of NVIDIA's CCCL compiled into `libggml-cuda` | Apache 2.0 (parts: Boost 1.0, BSD) | `CCCL-LICENSE.txt` |
| CUB, the same | BSD 3-Clause | `CCCL-LICENSE.txt` |
| libcu++, the same | Apache 2.0 with the LLVM exception | `CCCL-LICENSE.txt` |
| the speech model, GigaAM Multilingual v2 e2e RNNT (Q8_0), and Silero VAD 6.2.0 | MIT | `GigaAM-MIT.txt`, `Silero-VAD-MIT.txt` |
| Debian 13 and its packages: Python (PSF), glibc (LGPL) and others | each package's own | `/usr/share/doc/*/copyright` in the image |
