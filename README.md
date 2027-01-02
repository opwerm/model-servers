# model-servers

Small servers for models that run on your own hardware, each with its image and
Helm chart.

| server | what | image | chart |
|---|---|---|---|
| [`whisper/`](whisper/README.md) | speech to text (whisper.cpp) with CUDA, for a Jetson Orin | `ghcr.io/opwerm/whisper-server` | `oci://ghcr.io/opwerm/charts/whisper-server` |
| [`layout/`](layout/README.md) | the blocks of a scanned page and their reading order (PP-DocLayoutV4), on the processor, amd64 and arm64 | `ghcr.io/opwerm/layout-server` | `oci://ghcr.io/opwerm/charts/layout-server` |
| [`gate/`](gate/README.md) | several models that share one GPU (llama-swap, llama.cpp, whisper.cpp, gigaam-server), for a Jetson Orin | `ghcr.io/opwerm/model-gate` | `oci://ghcr.io/opwerm/charts/model-gate` |
| [`gigaam/`](gigaam/README.md) | speech to text in 21 languages (GigaAM Multilingual v2, transcribe.cpp), on the processor, amd64 and arm64 | `ghcr.io/opwerm/gigaam-server` | `oci://ghcr.io/opwerm/charts/gigaam-server` |
| [`gigaam/`](gigaam/README.md#on-the-gpu-of-a-jetson-orin), with CUDA | the same server with the encoder on the GPU of a Jetson Orin | `ghcr.io/opwerm/gigaam-server-cuda` | the chart of gigaam-server |

The models selected for these servers are listed, pinned, in
[`models/models.json`](models/models.json); `just model <name>` fetches one,
converts it if needed and checks it: [`docs/models.md`](docs/models.md).
A tag `models/<name>/v<version>-<precision>-r<n>` releases one as a public OCI
artifact: [packages](docs/models.md#packages).

## Where the models come from

None of these models was made here. Thank you to the people who made them and to
those who converted them for small hardware.

| model | made by | the file used here | prepared by | licence |
|---|---|---|---|---|
| [Whisper large-v3-turbo](https://huggingface.co/openai/whisper-large-v3-turbo), speech to text | OpenAI | ggml, 5 bits, 0.6 GB | [whisper.cpp](https://huggingface.co/ggerganov/whisper.cpp) (Georgi Gerganov and contributors) | MIT, Copyright (c) 2022 OpenAI |
| [GigaAM Multilingual v2](https://huggingface.co/ai-sage/GigaAM-Multilingual-v2), speech to text | Giga (ai-sage) | GGUF, 8 bits, 0.8 GB | [handy-computer](https://huggingface.co/handy-computer/gigaam-multilingual-v2-e2e-rnnt-gguf), the makers of transcribe.cpp | MIT, Copyright (c) 2026 Giga |
| [Silero VAD 6.2](https://github.com/snakers4/silero-vad), finds speech | Silero Team | ggml, 0.9 MB | [ggml-org](https://huggingface.co/ggml-org/whisper-vad) | MIT, Copyright (c) 2020-present Silero Team |
| [EmbeddingGemma 2](https://huggingface.co/google/embeddinggemma-2), search by meaning | Google | GGUF, 8 bits, 0.9 GB with its picture part | [ggml-org](https://huggingface.co/ggml-org/embeddinggemma-2-GGUF) | Apache 2.0; the model card says that deployments must adhere to the [Gemma Prohibited Use Policy](https://ai.google.dev/gemma/prohibited_use_policy) |
| [Qwen3-VL 2B Instruct](https://huggingface.co/Qwen/Qwen3-VL-2B-Instruct), describes pictures | Qwen | GGUF, mostly 4 bits, its picture part 8 bits, 1.6 GB | [Qwen](https://huggingface.co/Qwen/Qwen3-VL-2B-Instruct-GGUF) | Apache 2.0 |
| [PaddleOCR-VL 1.8](https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.8), reads text on pages | PaddlePaddle | GGUF, 16 bits, 1.8 GB | [PaddlePaddle](https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.8-GGUF) | Apache 2.0 |
| [PP-DocLayoutV4](https://huggingface.co/PaddlePaddle/PP-DocLayoutV4_onnx), finds the blocks of a page | PaddlePaddle | ONNX, 0.1 GB | PaddlePaddle | Apache 2.0 |
| [BGE reranker v2-m3](https://huggingface.co/BAAI/bge-reranker-v2-m3), sorts search results | BAAI | GGUF, 8 bits, 0.6 GB | **this repository**, with the converter of [llama.cpp](https://github.com/ggml-org/llama.cpp) | Apache 2.0; changed: the weights are in another format, most of them rounded to 8 bits |

Exact revisions and SHA-256 sums: [`models/models.json`](models/models.json).

### What the adapted files and servers give

On a Jetson Orin Nano Super with 8 GB, which the graphics chip and the processor
share.

**GigaAM on the graphics chip: more than 5 times faster, with the same model file.**
handy-computer's transcribe.cpp does this work: it puts the encoder on the
graphics chip and keeps the decoder on the processor. The server here is built
with that part switched on.

| one minute of speech, the same 100 recordings | seconds of work |
|---|---|
| on the Orin's processor, 6 threads | 24.3 |
| on its graphics chip | 4.3 |

Measured on 27 and 31 December 2026 on one board, with the same 100 recordings
of FLEURS (CC BY 4.0), 18 minutes of speech. The processor row is transcribe.cpp
0.6.0 alone; the graphics chip row is the image `gigaam-server-cuda` v0.1.0-r1
with its whole HTTP call. The texts are the same for 60 of the 100, because the
server finds the speech first and reads doubtful parts again, and the bare
program does not. The same server on an ordinary processor gives the same text
as the graphics chip for 98 of the 100.

**Smaller files: several models fit beside each other.** The same model, its
numbers stored with fewer bits:

| model | full size | the file used here | made smaller by |
|---|---|---|---|
| Whisper large-v3-turbo | 1.6 GB, 16 bits | 0.6 GB, 5 bits | whisper.cpp |
| GigaAM Multilingual v2 | 1.6 GB, 16 bits | 0.8 GB, 8 bits | handy-computer |
| EmbeddingGemma 2 | 1.5 GB, 16 bits | 0.9 GB, 8 bits | ggml-org |
| Qwen3-VL 2B Instruct | 4.3 GB, 16 bits | 1.6 GB, mostly 4 bits, picture part 8 | Qwen |
| BGE reranker v2-m3 | 2.3 GB, 32 bits | 0.6 GB, 8 bits | this repository |

How much faster the smaller files are than the full-size ones on this board is
not measured yet. Fewer bits can also make answers a little worse. PaddleOCR-VL
and PP-DocLayoutV4 are used as their maker publishes them.

**Licences.** The files of this repository are MIT, except those a server's
`LICENSES/` names otherwise. The images are not: they hold
programs and models under their own licences, and **the whisper-server,
model-gate and gigaam-server-cuda images hold NVIDIA libraries that are not
open source**
([`whisper/LICENSES/NVIDIA.md`](whisper/LICENSES/NVIDIA.md),
[`gate/LICENSES/NVIDIA.md`](gate/LICENSES/NVIDIA.md),
[`gigaam/nvidia/LICENSES/NVIDIA.md`](gigaam/nvidia/LICENSES/NVIDIA.md)). This project is not
affiliated with or endorsed by NVIDIA, OpenAI or the projects it builds.

## Releases

Each server is released on its own, by a tag on `master`:
`git tag whisper/v1.9.6-r3 && git push origin whisper/v1.9.6-r3`. The release
has the image, the chart, the SBOMs, the sources of the LGPL parts, the build
recipe and `SHA256SUMS`. Image tags never change; a rebuild is `-r<n+1>`. The
releases of the gigaam images, of model-gate from 0.2.0 and of whisper-server
from 1.9.6-r3 carry the sources of every Debian package in the image, those of
whisper-server also FFmpeg's; those of layout-server carry glibc's alone.

Check what you downloaded:

```sh
gh attestation verify oci://ghcr.io/opwerm/whisper-server:v1.9.6-r3 --repo opwerm/model-servers
gh attestation verify <file> --repo opwerm/model-servers
sha256sum -c SHA256SUMS
```

layout-server is released the same way by a tag
`layout/v<version>-r<n>`, where `<version>` is in
[`layout/VERSION`](layout/VERSION); one image tag holds amd64 and arm64. The
same lines check it, with `oci://ghcr.io/opwerm/layout-server:v<version>-r<n>`.

model-gate likewise, by a tag `gate/v<version>-r<n>` with
`<version>` in [`gate/VERSION`](gate/VERSION), arm64 only; check it with
`oci://ghcr.io/opwerm/model-gate:v<version>-r<n>`.

gigaam-server is released in the same way by a tag `gigaam/v<version>-r<n>`,
with `<version>` in [`gigaam/VERSION`](gigaam/VERSION); one image tag holds
amd64 and arm64. Check it with
`oci://ghcr.io/opwerm/gigaam-server:v<version>-r<n>`.

gigaam-server-cuda is released in the same way by a tag of its own,
`gigaam-cuda/v<version>-r<n>`, with the same version; arm64 only. Check it with
`oci://ghcr.io/opwerm/gigaam-server-cuda:v<version>-r<n>`.

## Working on it

`just lint` (or `sh scripts/lint.sh`) runs every check that needs no build. The
full image is built by CI on a pull request that changes a server, on a release
tag and by hand. A new server: [`docs/adding-a-server.md`](docs/adding-a-server.md).
