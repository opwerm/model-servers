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
| `engine` | `llama` or `whisper` |
| `args` | the engine's own flags; `--model` with an existing file is required |
| `memory_mib` | the memory this model needs with these flags, above 0 |
| `memory_source` | where the number comes from, for example the date and how it was measured |
| `upstream` | llama only: the second key may reach this engine's own API |

Measure `memory_mib` with the largest requests you send: the context size, the
pictures and the length of a recording change it.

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
  --fit off --cache-ram 0`, and a loopback address
- whisper: `--inference-path /v1/audio/transcriptions --convert --tmp-dir /tmp`,
  and a loopback address

Arguments with `'`, `$` or a control character are refused. Variables of the
environment that begin with `LLAMA_`, `GGML_` or `WHISPER_` are not passed to
the engines.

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
where the queue is drained; build llama-swap from source and offer the change to
its authors. Test `b2` fails when a new release behaves differently.

## Stopping

On SIGTERM llama-swap gives running requests 30 seconds, then stops the engines;
after 35 seconds it exits in any case. The chart's
`terminationGracePeriodSeconds` is 60. Keep it above 35.
