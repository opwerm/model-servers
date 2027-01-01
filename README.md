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
