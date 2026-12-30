# gigaam-server

Speech to text with [GigaAM Multilingual v2](https://huggingface.co/ai-sage/GigaAM-Multilingual-v2)
(e2e RNNT, Q8_0) on the processor, amd64 and arm64, with an OpenAI-shaped API.
The model is in the image. It runs on
[transcribe.cpp](https://github.com/handy-computer/transcribe.cpp) 0.6.0, built
from a pinned commit without any GPU backend.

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
 "segments": [{"id": 0, "start": 0.3, "end": 1.4, "text": "Hello there."}]}
```

- **Containers:** Ogg (Opus, Vorbis), WAV, MP3, FLAC, MP4/M4A (AAC, MP3, Opus,
  FLAC) and WebM (Opus, Vorbis). The reader is chosen by the first bytes and
  forced; playlists and lists of files are not read.
- **Form fields:** `file`; `response_format` (`json`, the default, or
  `verbose_json`); `language`, a code of the list above (`auto`, or a code the
  model does not have, is left to the model). Other fields are ignored.
- **Segments** are pieces of the recording between silences, at most 24 s each,
  with their times. Silence gives no segment. A recording is cut inside speech
  only when there is no pause in 24 s.
- **Not in the answer:** `language`, `avg_logprob`, `no_speech_prob`: the engine
  gives no such estimate for this model.
- `build` changes when an answer can change: the code, the models, the engine,
  the decoder, the kind of processor the engine chose and `--threads`. The same
  recording gives the same answer under one `build`.
- `GET /health` answers 200 `{"status": "ok", "build": ...}` once the models are
  loaded, 503 before.

| status | `{"error": ...}` | when |
|---|---|---|
| 400 | `audio`, `request` | damaged or without sound; not a form, no `file`, another `response_format` |
| 404 | `unknown` | another path |
| 408 | `timeout` | over `--max-work-seconds` |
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

Not released yet. Start from
[`chart/examples/one-client.yaml`](chart/examples/one-client.yaml). The chart
gives `/tmp` a volume of 1 GiB: a recording of two hours is about 460 MB while
it is worked on.

## With atoom

[`atoom-transcribe-openai`](https://atoom.id) uses it as it is:
`--address http://<service> --model gigaam --engine-name transcribe.cpp
--engine-version 0.6.0 --service <name> --reach network`, and
`--allow-plain-http` inside a cluster. Its default `--language auto` is right.
The answers carry no language, so the driver reports none. A recording of hours
takes many minutes: give the driver a `--wall` that fits (its default is 15
minutes; see [`SETTINGS.md`](SETTINGS.md) for the speed measured).

## Release

Not released yet. A tag `gigaam/v<version>-r<n>` on a commit of `master`, with
`<version>` as in [`VERSION`](VERSION), starts
[`release-gigaam.yaml`](../.github/workflows/release-gigaam.yaml): it builds and
tests the image on an amd64 and an arm64 runner, and publishes one image for
both, the chart, the SBOMs, the sources of FFmpeg and glibc, the build recipe
and `SHA256SUMS`, with attestations; how to check them is in the
[README](../README.md#releases) of the repository.

## Privacy and limits

- **No login.** Anyone who can connect can use it, so the chart's network policy
  is closed until you name the clients. It connects to nothing: FFmpeg is built
  without network support and the engine holds no network code.
- The log has status, sizes, length in seconds and time: no text, no file name,
  no byte of a recording. The engine's and FFmpeg's own messages are dropped.
- A recording is on disk only in a directory under `/tmp`, removed when the
  request ends, also after a fault; what a killed run left is removed at the
  next start.
- One recording at a time. A second one waits 3 s for the place, then gets 429.
- The text is a model's: it can hold words that were not said, above all in
  noise that sounds like speech.
- A client that closes its connection stops the work.

## Build

`just smoke-gigaam` builds the image for the machine you are on and runs the
tests: speech that espeak-ng makes during the build, in every container, a
recording of two minutes, silence, and damaged files. Another length:
`--build-arg LONG_SECONDS=1200`.

Licences of everything in the image: [`LICENSES/`](LICENSES/README.md).
