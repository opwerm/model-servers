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
   for two). The group of `/dev/nvmap` may be needed, see [Install](#install).
2. The log must name the CUDA device. whisper.cpp here is **changed by two
   patches** (see [Limits](#limits)): by
   [`require-gpu.patch`](require-gpu.patch), without `--no-gpu` a server that
   finds no GPU, or cannot initialize it, does not start. It exits with
   `no usable GPU` in the log instead of going on with the CPU.
3. `curl localhost:8080/health` says `ok`, and
   `curl -F file=@voice.ogg localhost:8080/v1/audio/transcriptions` returns the
   right text (use `kubectl port-forward`).

## Size

About 1.1 GB to download and 1.3 GB unpacked (an estimate until the first
build): `libcublasLt` alone is 607 MB, the speech model 574 MB.

## Install

```sh
helm install whisper oci://ghcr.io/opwerm/charts/whisper-server \
  --version 1.9.6-r3 -f my-values.yaml
```

Always give `--version`: `1.9.6-r3` counts as a pre-release for Helm, so it is
not picked without one. Start from
[`chart/examples/jetson-orin.yaml`](chart/examples/jetson-orin.yaml). The node
needs the NVIDIA container runtime.

**The GPU's device group.** On JetPack `/dev/nvmap` belongs to `root:video` with
mode 0440, and the server runs as 65532:65532, so the pod may need that group
(it depends on the machine; without a GPU the server does not start, and says
so). Look the number up on the node, it can differ (26 on JetPack 7.2):

```sh
stat -c %g /dev/nvmap
```

```yaml
podSecurityContext:
  supplementalGroups: [26]
```

Changes in `1.9.6-r3`:

- Uploads that could not be decoded are no longer left in `/tmp`.
- MP4/M4A with AAC sound is read, also when its times go back a little.
- MP2, Speex, and WAV with mu-law, A-law, ADPCM or 64-bit floating point are
  read.
- A file the server cannot read is answered 415 or 400, not 500, and so is a
  form field that is not a number (see [Use](#use)).
- The decoded length of one upload is limited, and the chart's `/tmp` is larger:
  1536 MiB, not 128 (see [Limits](#limits)).
- The decoding of one file ends after 30 minutes of processor time.
- `MALLOC_ARENA_MAX=2`: less memory is kept after long recordings
  ([`SETTINGS.md`](SETTINGS.md)).
- The image carries the licences of the CCCL headers compiled into the server.

Changes in `1.9.6-r2`: the server does not start without a GPU unless `--no-gpu`
is given, and the chart has `podSecurityContext.supplementalGroups`.

## Use

- `POST /v1/audio/transcriptions` (multipart field `file`), `GET /health`.
- **Audio formats:** Ogg (Opus, Vorbis, Speex, FLAC), FLAC, MP3, MP2, WAV
  (PCM, floating point, mu-law, A-law, IMA and Microsoft ADPCM, MP3, MP2) and
  MP4/M4A with AAC sound (MP3, Opus and FLAC sound in an MP4 too). Of a video
  only the sound is taken: there is no video decoder. The reader is chosen by
  the file's first bytes and forced; playlists and lists of files are not read.
  **Matroska/WebM and AAC without a container are not supported.**

| status | `{"error": ...}` | when |
|---|---|---|
| 400 | `the audio cannot be decoded` | one of the formats above, but damaged or without sound |
| 400 | `a form field that should be a number is not` | as it says |
| 413 | `the decoded audio is over the size limit of this server` | the recording is too long, see [Limits](#limits) |
| 415 | `unsupported audio format` | not one of the formats above, or sound that the decoder does not have (ALAC, for one) |
| 500 | `the audio could not be converted`, `failed to process audio` | a fault of the server |

Of an MP4, a decoder that runs out of memory answers 400, not 500: it ends the
same way for a file that declares an impossibly large table.

A cut or damaged MP4 is usually refused. A fragmented MP4 (some recorders write
these) that is cut inside a later fragment can give the text up to there, with
status 200. So can a cut or damaged file of another format, and files put one
after the other in one Ogg: see
[`SETTINGS.md`](SETTINGS.md#files-that-give-only-a-part).

Gaps in the time line of an MP4 are closed up, so the times of the segments
after a gap are earlier than in a player, by the length of the gap.
- Settings and what they were measured with: [`SETTINGS.md`](SETTINGS.md).

## Limits

- **No login.** Anyone who can connect can use it, and **`POST /load`** makes it
  load another model file. So the chart's network policy is closed until you name
  the clients.
- One request at a time; the others wait.
- `/health` says ok even if the voice detection model cannot be read.
- **Decoded length.** The image limits the decoded sound of one upload to
  600000000 bytes, about 5 hours (half that with `diarize`); a longer one is
  answered 413, and no part of it is transcribed. The number is chosen so that
  this happens before the chart's memory of 2560 MiB runs out (computed, not
  measured). To take longer ones, raise the memory limit,
  `--max-decoded-bytes` and `tmpSizeLimit` together: see
  [`SETTINGS.md`](SETTINGS.md#the-limit-on-decoded-length).
- The upload itself has no size limit; limit what clients send.
- An upload and its decoded copy are in `/tmp` only while they are decoded, and
  removed also after a fault. What a killed server left is removed at the next
  start.
- With `response_format=verbose_json` the text is cut at 60 characters: join
  `segments[].text` with nothing between. The form field
  `token_timestamps=false` avoids the cut; the words then have no times.
- `verbose_json` has no language probabilities.
  `no_language_probabilities=false` in a request adds them, at the cost of one
  more run of the encoder.
- The GPU is checked when the model is loaded. A `POST /load` that finds none
  ends the server, and `/health` does not notice a GPU that fails later.
- whisper.cpp is changed by two patches: [`require-gpu.patch`](require-gpu.patch)
  (no silent fall back to the processor) and [`uploads.patch`](uploads.patch)
  (temporary files, the forced reader, the statuses above).

## Build

`just smoke` builds the image, runs the release gate (licence texts present,
NVIDIA's three files identical to their packages, nothing else of NVIDIA's) and
tests without a GPU: user 65532, file modes, no setuid, model sums, the decoder
on each format, and that every needed library is in the image except
`libcuda.so.1`. It needs a native arm64 builder. The compile takes long and up to
3.9 GB of memory with 4 jobs.

The target `no-gpu-test`, part of `smoke`, builds the same patched sources
without CUDA and runs on any machine: this server does not start unless
`--no-gpu` is given ([`no-gpu-test.sh`](no-gpu-test.sh)), and it answers good,
damaged, unknown and broken-off uploads as above and leaves no file
([`requests-test.sh`](requests-test.sh)).

The CUDA packages come from NVIDIA's apt repository for Debian 13 (sbsa), with
the key pinned by fingerprint and each package by version and SHA-256
([`cuda/packages.sha256`](cuda/packages.sha256)). Renovate does not update them.
NVIDIA's container images are not used.

For a new whisper.cpp or FFmpeg, change the version **and** the commit or
SHA-256 in the Dockerfile, update `LICENSES/`, and measure again on the Orin.
