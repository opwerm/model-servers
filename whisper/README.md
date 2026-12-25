# whisper-server

`whisper-server` from [whisper.cpp](https://github.com/ggml-org/whisper.cpp)
1.9.6 with CUDA 13.2, for a **Jetson Orin with JetPack 7.2**, arm64 only. The
model (large-v3-turbo, q5_0) and the voice detection model are in the image.

> **Not all of this image is open source.** `/opt/cuda/lib` holds NVIDIA's
> `libcudart`, `libcublas` and `libcublasLt` under the
> [NVIDIA CUDA Toolkit EULA](LICENSES/NVIDIA.md), not MIT. Read it before you use
> or copy the image. Everything else: [`LICENSES/`](LICENSES/README.md).

## Before you rely on it: start it on the Orin

CI builds and checks the files of the image but **never starts the server in
it**: nothing of NVIDIA's runs on a build machine. So before every new digest
goes to work, start it once on the Orin:

1. Install the chart with the new digest (one server at a time: there is no room
   for two). Set the group of `/dev/nvmap`, see [Install](#install).
2. The log must name the CUDA device. whisper.cpp here is **changed by one
   patch** ([`require-gpu.patch`](require-gpu.patch)): without `--no-gpu`, a
   server that finds no GPU, or cannot initialize it, does not start. It exits
   with `no usable GPU` in the log instead of going on with the CPU.
3. `curl localhost:8080/health` says `ok`, and
   `curl -F file=@voice.ogg localhost:8080/v1/audio/transcriptions` returns the
   right text (use `kubectl port-forward`).

## Size

About 1.1 GB to download and 1.3 GB unpacked (an estimate until the first
build): `libcublasLt` alone is 607 MB, the speech model 574 MB.

## Install

```sh
helm install whisper oci://ghcr.io/opwerm/charts/whisper-server \
  --version 1.9.6-r2 -f my-values.yaml
```

Always give `--version`: `1.9.6-r2` counts as a pre-release for Helm, so it is
not picked without one. Start from
[`chart/examples/jetson-orin.yaml`](chart/examples/jetson-orin.yaml). The node
needs the NVIDIA container runtime.

**The GPU's device group.** On JetPack `/dev/nvmap` belongs to `root:video` with
mode 0440, and the server runs as 65532:65532, so the pod needs that group.
Look the number up on the node, it can differ (26 on JetPack 7.2):

```sh
stat -c %g /dev/nvmap
```

```yaml
podSecurityContext:
  supplementalGroups: [26]
```

Changes in `1.9.6-r2`: the server does not start without a GPU unless `--no-gpu`
is given, and the chart has `podSecurityContext.supplementalGroups`.

## Use

- `POST /v1/audio/transcriptions` (multipart field `file`), `GET /health`.
- **Audio formats:** Ogg (Opus, Vorbis), FLAC, MP3 and WAV. **AAC, MP4/M4A, MOV
  and Matroska/WebM are not supported** (left out of the decoder for now).
- Settings and what they were measured with: [`SETTINGS.md`](SETTINGS.md).

## Limits

- **No login.** Anyone who can connect can use it, and **`POST /load`** makes it
  load another model file. So the chart's network policy is closed until you name
  the clients.
- One request at a time; the others wait.
- `/health` says ok even if the voice detection model cannot be read.
- A file that the decoder rejects gives HTTP 500 and stays in `/tmp`; limit the
  size of what clients send.
- With `response_format=verbose_json` the text is cut at 60 characters: join
  `segments[].text` with nothing between. The form field
  `token_timestamps=false` avoids the cut; the words then have no times.
- `verbose_json` has no language probabilities.
  `no_language_probabilities=false` in a request adds them, at the cost of one
  more run of the encoder.
- The GPU is checked when the model is loaded. A `POST /load` that finds none
  ends the server, and `/health` does not notice a GPU that fails later.
- whisper.cpp is changed by one patch, [`require-gpu.patch`](require-gpu.patch).

## Build

`just smoke` builds the image, runs the release gate (licence texts present,
NVIDIA's three files identical to their packages, nothing else of NVIDIA's) and
tests without a GPU: user 65532, file modes, no setuid, model sums, the decoder
on each format, and that every needed library is in the image except
`libcuda.so.1`. It also builds the same patched sources without CUDA and checks
that this server does not start unless `--no-gpu` is given
(target `no-gpu-test`). It needs a native arm64 builder. The compile takes long and up to
3.9 GB of memory with 4 jobs.

The CUDA packages come from NVIDIA's apt repository for Debian 13 (sbsa), with
the key pinned by fingerprint and each package by version and SHA-256
([`cuda/packages.sha256`](cuda/packages.sha256)). Renovate does not update them.
NVIDIA's container images are not used.

For a new whisper.cpp or FFmpeg, change the version **and** the commit or
SHA-256 in the Dockerfile, update `LICENSES/`, and measure again on the Orin.
