# model-gate

One address for several models that share one GPU. A request names a model; the
gate starts that model, stops one that is in the way after its work is done, and
passes the request on. It is [llama-swap](https://github.com/mostlygeek/llama-swap)
in front of `llama-server` ([llama.cpp](https://github.com/ggml-org/llama.cpp)),
`whisper-server` ([whisper.cpp](https://github.com/ggml-org/whisper.cpp)) and
[gigaam-server](../gigaam/README.md), with CUDA for a Jetson Orin with JetPack
7.2.

The image holds no model but gigaam-server's voice detector. The host mounts the model files and writes the
settings: which models there are, how much memory each needs, and which may be
there at the same time. Every field: [`SETTINGS.md`](SETTINGS.md).

The image has run on a Jetson Orin: speech, embedding, reranking and photo models,
one after the other. A long run of many hours has not been tried yet.

## What it does, and what not

- A running request is never cut off to make room for another model.
- At SIGTERM the gate stops listening at once. Running requests get up to 30
  seconds; what still runs then is cut off.
- **A model that is kept busy without a pause keeps a model of another set
  waiting; send one kind of work at a time.** llama-swap lets a new request for
  the model that is there go past one that waits for it to leave.
- A model that needs more than `usable_mib` together with its set stops the
  start, with one line that says which set. A model without a measured memory
  number stops it too.
- A model takes two requests at a time, running or waiting. The next one gets
  429 with `Retry-After`. Right after a caller went away, its place may still be
  counted as taken for a moment.
- **A gigaam model works on one recording at a time.** A second request waits
  3 s for its turn and then gets 429 with `Retry-After`. It needs a
  `Content-Length`: a chunked upload gets 400. It takes uploads up to 32 MiB
  (its `--max-bytes`), and the gate takes none above `max_request_mib`
  ([`SETTINGS.md`](SETTINGS.md#the-gigaam-engine)).
- A whisper model answers a file that it cannot decode with 400, one of a format
  that it does not read with 415, and a recording over about 5 hours of decoded
  sound with 413 ([`../whisper/README.md`](../whisper/README.md#use)).
- A model that fails to load, or takes longer than `load_timeout_s`, answers the
  request with **500**. A caller cannot tell this from an error of the request.
  An engine that dies during a request answers 502.
- No request or answer is kept or written to the log.

## Use

| path | for |
|---|---|
| `POST /v1/chat/completions`, `/v1/completions`, `/v1/embeddings`, ... | llama models, the model named in the body |
| `POST /v1/audio/transcriptions` | whisper and gigaam models, `model` as a field of the form |
| `GET /v1/models` | the names |
| `/upstream/<model>/...` | the engine's own API, only for the second key and the models marked `upstream` |
| `GET /health` | no key; starts no model |

Everything else needs `Authorization: Bearer <key>`. A few paths of llama-swap
answer without a key: `/health`, `/wol-health`, `/`, `/ui`, `/favicon.ico` and
`GET /upstream` (a redirect). llama-swap's web page is not built in: `/ui/` and
`/favicon.ico` answer 404.

`GET /v1/models` with the callers' key says for each model
`"status": {"value": "loaded"}` or `"unloaded"`. `loaded` means that its engine
is there in some form: a model that is starting (or waiting in the memory check)
or stopping counts as loaded.

### The two keys

The callers' key may ask models. It may not unload them, read logs or what runs,
or reach an engine's own API.

A second key, only when a model has `"upstream": true`, may also call
`/upstream/<model>/` for those models, for what the `/v1` paths do not carry
(llama-server's own `/embeddings`, `/props` and `/tokenize`). It is the
**whole** API of that llama-server, without its slot, property-change and
metrics pages, so give it only to the caller that needs it. whisper models
cannot be marked: their server can be told to load any file.

## Install

```sh
kubectl create secret generic model-gate-key --from-file=api-key=./api-key
helm install gate oci://ghcr.io/opwerm/charts/model-gate --version <version> -f my-values.yaml
```

Start from [`chart/examples/jetson-orin.yaml`](chart/examples/jetson-orin.yaml).
The chart runs one replica: the memory limit of the settings holds only for one
gate on one GPU.

Memory of a Jetson is shared by the processor and the GPU. The gate does not
measure what a model needs: it trusts the numbers in the settings. A board that
runs out of memory loses its programs within seconds, so measure every model
file before you add it, also a new version of one you had. With `min_free_mib`
the gate also looks, before each load, whether the node has that memory
available, and does not start the model if not
([`SETTINGS.md`](SETTINGS.md#the-memory-check-before-a-load)).

## First start on the board

1. `GET /health` answers 200 at once: no model is loaded yet.
2. Ask each model once. The log names the model that starts; with
   `log_engines` it also holds the engine's lines, which must name the CUDA
   device. A llama model is started with `--device CUDA0` and refuses to run
   without a GPU.

## Privacy

- The gate's log has the path, status, size and time of each request. No body.
- The engines' lines are **off** by default: `whisper-server` logs the name of
  an uploaded file. Turn `log_engines` on to find a fault, and off again.
- Each speech model has its own directory for uploads and decoded sound,
  `/tmp/speech-<n>`, `<n>` its place in `models`, which only the gate's user may
  open. It is emptied before the engine starts and after it has ended, also
  after a crash or a kill, unless the `gate-start` in front of the engine is
  killed too; then at the next start of that model or of the gate. It is emptied
  when the gate starts.
- `whisper-server` removes an upload and its decoded copy after each request,
  also one that it refused. What can stay: after a crash of the whole
  container, or when the gate is stopped and does not wait for the engine to
  end, the files stay until the gate starts again in the same pod or the pod
  goes.
- llama-swap writes a large upload to `/tmp` while it reads it, and removes it
  after the request. If llama-swap itself is killed, that file stays until the
  pod goes.

## Release

A tag `gate/v<version>-r<n>` on a commit of `master`, with
`<version>` as in [`VERSION`](VERSION), starts
[`release-model-gate.yaml`](../.github/workflows/release-model-gate.yaml):
`git tag gate/v0.2.0-r1 && git push origin gate/v0.2.0-r1`. The releases of
whisper-server and gigaam-server-cuda that the image takes its parts from come
first, and `gate/Dockerfile` names both by digest. On an arm64 runner the
workflow checks those two releases, tests and builds the image, and publishes it
with the chart, the SBOMs, the sources of FFmpeg and of every Debian package
in the image, the build recipes (this one's and those two releases') and
`SHA256SUMS`, with attestations; how to check them is in the
[README](../README.md#releases) of the repository. Image tags never change; a
rebuild is `-r<n+1>`, and a change of the gate raises `VERSION`.

## Build and test

`sh gate/test/run.sh` (or `just test-gate`) runs the tests of the start program,
and the real llama-swap in front of a stand-in engine: no GPU and no model. It
needs Go, and Docker to build llama-swap as the image does.

`just smoke-gate` builds the image and runs its checks. It needs a native arm64
builder. `whisper-server`, `ffmpeg` and NVIDIA's libraries are not built again:
they are copied from this repository's released `whisper-server` image, by
digest, and gigaam-server from its released `gigaam-server-cuda` image, by
digest too. `llama-server` and llama-swap are built from pinned commits,
llama-swap without its web page.

Licences of everything in the image: [`LICENSES/`](LICENSES/README.md). **The
image holds NVIDIA libraries that are not open source**
([`LICENSES/NVIDIA.md`](LICENSES/NVIDIA.md)).
