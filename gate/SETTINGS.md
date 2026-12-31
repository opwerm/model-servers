# The gate's settings

One JSON file, `/etc/gate/settings.json` (the chart writes it from
`settings:`). It is read at start only. A field that is not known, or a value
that is not allowed, stops the start with one line.

**None of the values below was measured on a GPU.** Every number in the examples
is made up.

| field | default | meaning |
|---|---|---|
| `listen` | none, required | the address, `0.0.0.0:8080` in the chart |
| `usable_mib` | none, required | the memory all models of one set may need together |
| `min_free_mib` | 0, off | the memory check before a load (below): what must stay available on top of the model's `memory_mib` |
| `api_key_file` | none, required | the callers' key, one word (the chart sets it) |
| `upstream_key_file` | none | the second key; required exactly when a model has `upstream` (the chart sets it) |
| `load_timeout_s` | 600, not measured | how long a model may take to load, 15 to 3600. Large models on a slow disk take minutes |
| `max_request_mib` | 64, not measured | the largest request body, 1 to 1024. llama-swap keeps a whole request in memory |
| `log_engines` | false | also log the engines' lines |
| `models` | none, required | see below |
| `sets` | none, required | lists of model names that may be there at the same time; each model is in one set at least, and may be in several |

A model:

| field | meaning |
|---|---|
| `name` | what a request names: letters, digits, dot, dash, underscore |
| `engine` | `llama`, `whisper` or `gigaam` ([below](#the-gigaam-engine)) |
| `args` | the engine's own flags; `--model` with an existing file is required |
| `memory_mib` | the memory this model needs with these flags, above 0 |
| `memory_source` | where the number comes from, for example the date and how it was measured |
| `upstream` | llama only: the second key may reach this engine's own API |

Measure `memory_mib` with the largest requests you send: the context size, the
pictures and the length of a recording change it. For a whisper model, measure
`memory_mib` again with long recordings when the gate takes a new whisper-server:
1.9.6-r3 reads more formats, and takes up to 600000000 bytes of decoded sound
([`../whisper/SETTINGS.md`](../whisper/SETTINGS.md)).

## The memory check before a load

With `min_free_mib` above 0, llama-swap starts each engine through `gate-start`
itself. It reads `MemAvailable` of `/proc/meminfo` and wants the model's
`memory_mib` + `min_free_mib`. It waits up to 5 s for the memory of a model that
has just stopped to come back. Then it either becomes the engine, in the same
process, or ends without starting it:

```
gate-start: model big-chat: not started: 6200 MiB needed, 5100 MiB available
```

This line is in the gate's log, also with `log_engines` off. The caller gets
**500**, as for every load that fails. A `MemAvailable` that cannot be read
refuses the load too.

Before it becomes the engine, it sets the engine's `oom_score_adj` to 1000, so
that the kernel takes an engine first and not another program of the node. If
that is not possible, it says so in one line and goes on.

**It is a guard, not a reservation:** two models that load at the same moment
can each see the same memory as free, and an engine may take more later than
`memory_mib` says.

## Flags

`args` may hold only flags on a list, `allowedFlags` in
[`start/settings.go`](start/settings.go): files of the model, sizes, sampling,
templates and the kind of answer. A flag and its value are two arguments; the
form `--flag=value` is refused. Every other flag stops the start, because some
let a model run on the processor, use more memory than was measured, open
another way in, or keep on the disk what callers send. If you miss one, it is
added after a look at what it does.

Set by the gate:

- llama: `--device CUDA0 --n-gpu-layers all --offline --no-ui --no-slots
  --fit off --cache-ram 0`, a loopback address, and `--alias <name>`, so that
  the engine's answers and `/props` name the model as the settings do
- whisper: `--inference-path /v1/audio/transcriptions --convert`, `--tmp-dir`
  with the model's own directory ([`/tmp`](#tmp)), a loopback address, and `MALLOC_ARENA_MAX=2` in its environment, which the
  whisper image sets and which would be lost here (less memory is kept after
  long recordings)
- whisper: `--max-decoded-bytes 600000000`, about 5 hours of sound (half that
  with `--diarize`); a longer recording is answered 413. It is the one of these
  that `args` may replace: it comes before them, and the last value holds. Its
  value is a whole number of bytes above 0, without units: anything else, such
  as `1e9` or `600MB`, stops the start. To raise it, raise `tmpSizeLimit`
  ([`/tmp`](#tmp)) and measure `memory_mib` again
- gigaam: `--vad /opt/gigaam/vad.bin --ffmpeg /opt/gigaam/ffmpeg`, and a
  loopback address. Allowed in `args` besides `--model`: `--threads`,
  `--max-bytes`, `--max-seconds`, `--max-work-seconds`, `--read-timeout`
  ([`../gigaam/SETTINGS.md`](../gigaam/SETTINGS.md))
- whisper and gigaam: `TMPDIR`, `TEMP` and `TMP` are the model's own directory,
  whatever the container's environment says

Arguments with `'`, `$` or a control character are refused. Variables of the
environment that begin with `LLAMA_`, `GGML_` or `WHISPER_` are not passed to
the engines.

## The gigaam engine

gigaam-server ([`../gigaam/README.md`](../gigaam/README.md)) with the encoder
on the GPU, for `POST /v1/audio/transcriptions`. It has run on a Jetson
Orin, by turns with the other models.

| | |
|---|---|
| start | a Python program; ready when its `/health` answers 200 (503 while it loads) |
| stop | SIGTERM, and it ends at once. A swap waits until the process has ended before the next model starts, so its memory is given back first ([Stopping](#stopping)) |
| an error of the engine | that request gets 500 and the server ends (exit code 70). The next request for the model starts it afresh; it can get 502 until the old one has ended |
| a crash inside CUDA | the request gets 502; the next one starts it afresh, and can get 502 until the old one has ended |
| no GPU | it does not start: the request gets 500, the gate's log says `starting <model> failed`. The reason, `cannot run on CUDA`, is there only with `log_engines` |
| requests while it ends | 503 from the server, or 502 when it is just gone |
| requests at a time | one recording. A second request waits 3 s for its turn, then gets 429 with `Retry-After`; a third gets 429 from the gate at once |
| upload | needs a `Content-Length`: a chunked one gets 400 |
| largest upload | 32 MiB, the server's `--max-bytes`, beside the gate's `max_request_mib`: the smaller one holds. Both count the whole request. To take more, raise both, and see [`/tmp`](#tmp) |
| `/tmp` | a recording is decoded there: two hours, the longest by default, are about 460 MB ([`/tmp`](#tmp)) |

Nothing is started again on its own, so a model that cannot run does not loop:
each request for it gets an error.

After an error the server ends once its answers have reached their clients:
normally at once, after up to about 90 s in the worst case.

No `memory_mib` is given for it here: measure your own, with your model file and
the longest recordings you send, and with the other models of its set loaded.

## Fixed in llama-swap's configuration

| setting | why |
|---|---|
| two requests per model, running or waiting | a caller learns early that it has to wait |
| no time to live | a model leaves only to make room |
| no captured requests, no request log | nothing a caller sends is kept |
| keys in an `authFile`, never the "operator" grant | a plain llama-swap key may also unload models and read logs |
| `healthCheckTimeout` = `load_timeout_s` | |
| no helper agent, no performance recording | not needed |

## Known limit: a busy model keeps others waiting

llama-swap 287 starts a new request for a model that is there before it looks at
requests that wait for that model to leave. A change that would repair it, not
made here: in `internal/router/scheduler/fifo.go` take that shortcut only when
no queued request needs this model to leave, both at the start of a request and
where the queue is drained. The image builds llama-swap from source, so it can
carry such a patch; offer the change to its authors too. Test `b2` fails when a new release behaves differently.

## `/tmp`

The only place the gate can write, limited by the chart's `tmpSizeLimit`,
1536Mi by default. **Going over the limit evicts the whole pod**: every model, and every
request under way, not only the one that filled it.

Each speech model writes into a directory of its own, `/tmp/speech-<n>`, `<n>`
its place in `models`, so that one model cannot remove another's files. It is
emptied before its engine starts and after it has ended, however it ended
(`gate-start` stays in front of the engine for that), unless the `gate-start` in
front of it is killed too; then at the next start of that model or of the gate.
Every one of them is emptied when the gate starts.

What a recording takes there while it is transcribed, computed and not measured:
the upload, and its decoded copy.

| engine | decoded copy | the longest recording it takes | in `/tmp` at most |
|---|---|---|---|
| gigaam | about 220 MiB an hour | `--max-seconds`, 2 hours by default | about 440 MiB and the upload, 32 MiB by default |
| whisper | about 110 MiB an hour | `--max-decoded-bytes`, 600000000 bytes, about 5 hours | about 572 MiB and the upload, at most `max_request_mib` (64) |

The decoder writes one last block past a limit. What runs at the same time
shares `tmpSizeLimit`: one recording for each speech model of a set, and uploads
that llama-swap holds there while it reads them. 1536Mi has room for one whisper
and one gigaam model at once. A compressed upload of 64 MiB can be many hours
long; that is why the limits above are on the decoded length. Raise
`tmpSizeLimit` together with one of them or with `max_request_mib`, and when a
set holds more speech models.

## Stopping

A model that has to make room gets SIGTERM, sent to its process group, and
SIGKILL 10 seconds later if the engine is still there; when the engine has
gone, what is left of its group is killed at once (`gate-start` is
llama-swap's `cmdStop`). Without that, llama-swap would wait `load_timeout_s`,
ten minutes by default, for an engine that does not end. For a speech model the
`gate-start` in front of the engine sends that SIGKILL after the 10 seconds,
ends what the engine started, and empties its directory.

On SIGTERM llama-swap gives running requests 30 seconds, then stops the engines;
after 35 seconds it exits in any case. The chart's
`terminationGracePeriodSeconds` is 60. Keep it above 35.
