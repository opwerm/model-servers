# gigaam-server

Speech to text with [GigaAM Multilingual v2](https://huggingface.co/ai-sage/GigaAM-Multilingual-v2)
(e2e RNNT, Q8_0) on the processor, amd64 and arm64, with an OpenAI-shaped API.
The model is in the image. It runs on
[transcribe.cpp](https://github.com/handy-computer/transcribe.cpp) 0.6.0, built
from a pinned commit without any GPU backend.

A second image of the same server, `gigaam-server-cuda`, runs the encoder
[on the GPU of a Jetson Orin](#on-the-gpu-of-a-jetson-orin). Everything below
holds for both, unless said otherwise.

The model writes Russian, English, German, Dutch, French, Spanish, Italian,
Portuguese, Polish, Romanian, Belarusian, Kazakh, Kyrgyz, Uzbek, Tajik,
Turkmen, Azerbaijani, Georgian, Armenian, Bashkir and Tatar, with punctuation.
It works out the language by itself and **does not say which one it heard**.

## Use

```sh
curl -F file=@voice.ogg -F response_format=verbose_json localhost:8080/v1/audio/transcriptions
```

```json
{"task": "transcribe", "duration": 5.2, "text": "Hello there.",
 "build": "gigaam-multilingual-v2-e2e-rnnt-0123456789ab",
 "segments": [{"id": 0, "start": 0.3, "end": 1.4, "text": "Hello there."}],
 "unread": []}
```

- **Containers:** Ogg (Opus, Vorbis), WAV (PCM of 8 to 32 bits, or 32-bit float),
  MP3, FLAC, MP4/M4A (AAC, MP3, Opus, FLAC) and WebM (Opus, Vorbis). The reader
  is chosen by the first bytes and forced; playlists and lists of files are not
  read.
- **Form fields:** `file`; `response_format` (`json`, the default, or
  `verbose_json`); `language`, a code of the list above (`auto`, or a code the
  model does not have, is left to the model). Other fields are ignored.
- **Segments** are pieces of the recording between silences, at most 24 s each,
  with their times. Silence gives no segment. A recording is cut inside speech
  only when there is no pause in 24 s.
- **A piece that reads too thin is read again in parts.** For some pieces of
  speech the model gives no text, or far too little, while their halves give
  all words. When a piece longer than 4 s gives fewer than 3 characters for
  each second, it is cut at its quietest place near the middle and both halves
  are read, again down to about 4 s; the longer reading is kept. Such pieces
  cost up to about four times the work.
- **Invented words.** In a mix of several voices the parts can give words that
  nobody said, and these can stay in the text. Only one thing is dropped: the
  reading of a part that is nothing but one word, 8 times or more.
- **Time.** Every piece is read once first; the thin ones are read again after
  that, the emptiest first, while `--max-work-seconds` is not used up. A piece
  that is not reached keeps its first reading. So 408 comes only when the first
  reading does not end in time.
- **`unread`** lists the times, `{"start": , "end": }`, where the voice detector
  heard speech and the answer has no text for it: nothing came out down to parts
  of about 4 s, or there was no time to try. It is **only in `verbose_json`**,
  not in `json`, the default. It is empty when there is nothing. Music and noise
  can look like speech, so it is not an error; where it matters that no speech
  is lost, ask for `verbose_json` and listen there. A piece that gave some text,
  but not all of it, is not listed.
- **Cut and damaged files.** An MP4 file that is cut short or damaged is refused
  with 400, and so is a FLAC file that gives fewer samples, by more than one
  block, than its header says it holds (a header that says nothing is not
  checked). A part cut out of a FLAC file with `ffmpeg -c copy` keeps the old
  length in its header, so it is refused too. A WAV, MP3, Ogg or WebM
  recording that is cut or damaged gives the text up to the damage, or around
  it, with status 200; damage inside a WAV cannot be seen at all. So a WAV
  written to a pipe, with no or a wrong length in its header, is read, as are an
  MP3 cut out of a longer one and MP3s glued together.
- **Not in the answer:** `language`, `avg_logprob`, `no_speech_prob`: the engine
  gives no such estimate for this model.
- `build` changes when an answer can change: the code, the models, the engine,
  the decoder, the kind of processor the engine chose and `--threads`. The same
  recording gives the same answer under one `build`. It names the backend:
  `gigaam-multilingual-v2-e2e-rnnt-<12 digits>` on the processor,
  `gigaam-multilingual-v2-e2e-rnnt-cuda-<12 digits>` on CUDA, where it also
  changes with NVIDIA's libraries. The two can give slightly different text.
- `GET /health` answers 200 `{"status": "ok", "build": ...}` once the models are
  loaded, 503 before.

| status | `{"error": ...}` | when |
|---|---|---|
| 400 | `audio`, `request` | damaged or without sound; not a form, no `file`, another `response_format` |
| 404 | `unknown` | another path |
| 408 | `timeout` | decoding, or the first reading, over `--max-work-seconds` |
| 413 | `too_large`, `too_long` | over `--max-bytes`, over `--max-seconds` |
| 415 | `audio` | not one of the containers above |
| 429 | `busy` | a recording is at work; see `Retry-After` |
| 503 | `loading` | not ready; see `Retry-After` |
| 500 | `failed` | anything else |

## Options

| option | default | what |
|---|---|---|
| `--listen` | `127.0.0.1:8080` (the image: `0.0.0.0:8080`) | `host:port` or `unix:/path` |
| `--threads` | 4 | processor threads |
| `--max-bytes` | 32 MiB | the largest request |
| `--max-seconds` | 7200 | the longest recording |
| `--max-work-seconds` | 1800 | the longest work on one recording |
| `--read-timeout` | 60 | seconds for a whole request to arrive |

The other settings and where they come from: [`SETTINGS.md`](SETTINGS.md).

## Install

```sh
helm install speech oci://ghcr.io/opwerm/charts/gigaam-server --version <version> -f my-values.yaml
```

Start from
[`chart/examples/one-client.yaml`](chart/examples/one-client.yaml). The chart
gives `/tmp` a volume of 1 GiB: a recording of two hours is about 460 MB while
it is worked on.

## On the GPU of a Jetson Orin

`gigaam-server-cuda` is for a Jetson Orin with JetPack 7.2 (CUDA 13.2, compute
capability 8.7), arm64 only. It is the same server, with the same pieces and the
same guard; the image starts it with [`cuda.py`](cuda.py), which puts the model
on CUDA. Only the encoder is on the graphics chip: the voice detector, the
sound's features and the decoder run on the processor. The image is
`ghcr.io/opwerm/gigaam-server-cuda:v<version>-r<n>`; check it with
`oci://ghcr.io/opwerm/gigaam-server-cuda:v<version>-r<n>`, as the
[README](../README.md#releases) of the repository says. It holds three NVIDIA
libraries that are not open source:
[`nvidia/LICENSES/NVIDIA.md`](nvidia/LICENSES/NVIDIA.md).

It never goes to the processor instead:

- without the node's driver, without a CUDA device, or with a model that is not
  on CUDA after loading, it does not start: the log says `cannot run on CUDA`,
  the exit code is 1;
- after an error of the engine while it reads a recording, that request gets
  500, also when its time was over, and the server ends (exit code 70), so that
  it is started again. It ends once the answers under way have reached their
  clients: normally at once, after about 30 s when a client does not read, and
  after up to about 90 s in the worst case (the answer to the failed request and
  another answer both stuck). Until then `/health` and new recordings get 503.
  Whatever stops the server must wait that long: the chart's liveness probe
  restarts it only after 2 minutes or more of 503;
- an error inside CUDA itself ends the process at once, in ggml: the client sees
  a closed connection.

**Tested on an NVIDIA Jetson Orin Nano Super (8 GB)** (JetPack 7.2): the texts are right, and
without the graphics chip it refuses to start.

Measured there on 31 December 2026, with a build of the same files made before
the release:

| | |
|---|---|
| one minute of speech | 4.4 s of work |
| a recording of 30 minutes | 139.6 s |
| memory | 1565 MiB |
| ready after the start | 7 to 12 s |

That is one board, so measure your own. Only the encoder is on the graphics chip,
so the server also needs a processor core. The memory limit in the example is
2 GiB.

Install it with the same chart and
[`chart/examples/jetson-orin.yaml`](chart/examples/jetson-orin.yaml): the image,
the runtime class `nvidia`, and, where `/dev/nvmap` on the node is closed to
other users (`root:video`, mode 0440), that device's group. On the tested
machine the group was not needed. **Before a new image goes to work, start it
once on the Orin:** no build machine runs it on a GPU. The log must say
`ready build=...-cuda-...`, and a recording must give the right text.

Build, on amd64 with QEMU for arm64: `just smoke-gigaam-cuda`. It runs the
release gate (licence texts, NVIDIA's three files identical to their packages,
nothing else of NVIDIA's), starts the image without a GPU and the same server on
an engine built without CUDA (both must refuse), and tests the decoder. It
downloads about 1.2 GB of NVIDIA's packages, pinned by SHA-256 in
[`nvidia/packages.sha256`](nvidia/packages.sha256); Renovate does not update
them.

A tag `gigaam-cuda/v<version>-r<n>` starts
[`release-gigaam-cuda.yaml`](../.github/workflows/release-gigaam-cuda.yaml). It
publishes the image and a values file with its tag and digest, not a chart: the
chart is that of a `gigaam/v...` release. With them go the FFmpeg source, the
sources of every Debian package in the image and the build recipe. The build of
[model-gate](../gate/README.md) takes gigaam-server from the released image.

## With atoom

[`atoom-transcribe-openai`](https://atoom.id) uses it as it is:
`--address http://<service> --model gigaam --engine-name transcribe.cpp
--engine-version 0.6.0 --service <name> --reach network`, and
`--allow-plain-http` inside a cluster. Its default `--language auto` is right.
The answers carry no language, so the driver reports none. A recording of hours
takes many minutes, in the worst case all of `--max-work-seconds` (30 minutes):
give the driver a `--wall` that fits (its default is 15 minutes; see
[`SETTINGS.md`](SETTINGS.md) for the speed measured).

## Release

A tag `gigaam/v<version>-r<n>` on a commit of `master`, with
`<version>` as in [`VERSION`](VERSION), starts
[`release-gigaam.yaml`](../.github/workflows/release-gigaam.yaml): it builds and
tests the image on an amd64 and an arm64 runner, and publishes one image for
both, the chart, the SBOMs, the sources of FFmpeg and of every Debian package
in the image, the build recipe and `SHA256SUMS`, with attestations; how to
check them is in the [README](../README.md#releases) of the repository.

## Privacy and limits

- **No login.** Anyone who can connect can use it, so the chart's network policy
  is closed until you name the clients. It connects to nothing: FFmpeg is built
  without network support and the engine holds no network code.
- The log has status, sizes, length in seconds and time: no text, no file name,
  no byte of a recording. FFmpeg's and the engine's own messages are dropped,
  but for one line that ggml prints at start: the code it loaded for the
  processor.
- A recording is on disk only in a directory under `/tmp`, removed when the
  request ends, also after a fault; what a killed run left is removed at the
  next start.
- One recording at a time. A second one waits 3 s for the place, then gets 429.
- 16 connections at once. When all are taken, the oldest one that has sent no
  request is closed, so idle connections do not keep `/health` from answering.
- The text is a model's: it can hold words that were not said, above all in
  noise that sounds like speech.
- A sentence can be lost without a mark in `unread`: in two hours of read
  speech 4.5 % of the words were missing from the answers, 22 % in the worst
  recording (one English speaker), and `unread` covered 10 seconds. Much of
  the loss in two English recordings came from very quiet clips: with every
  clip at one level before joining, 2.9 % were missing over all. The worst
  recording stayed at 22 %; 27 of its 68 missing words are numbers that the
  answer writes in digits, which the count does not see
  ([SETTINGS.md](SETTINGS.md#loudness)).
- A client that closes its connection stops the recognition. Decoding and
  voice detection are not interrupted: the work ends when they are done.

## Build

`just smoke-gigaam` builds the image for the machine you are on and runs the
tests: speech that espeak-ng makes during the build, in every container, a
recording of two minutes, about five minutes of speech without a pause (95 % of
its words have to be found), silence, and damaged files. Another length:
`--build-arg LONG_SECONDS=1200`.

Licences of everything in the image: [`LICENSES/`](LICENSES/README.md); in the
CUDA image also [`nvidia/LICENSES/`](nvidia/LICENSES/README.md).
