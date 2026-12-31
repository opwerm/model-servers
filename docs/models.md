# Models

[`models/models.json`](../models/models.json) lists the models that were
selected for these servers. For each one it says what it is for, where it comes
from (repository and full revision), the size and SHA-256 of each file, the
licence, the board it is meant for and the server that uses it. The boards are
`orin` (Jetson Orin) and `rk1` (RK3588, Turing RK1).

The board is where a model was selected to run, not the only place where its
server can. `gate` is for the Orin: on an RK1 the llama.cpp models of the list
need a `llama-server` of your own, which this repository does not have.

The list and the tool do not choose a model. A person does.

## Get the models

```sh
just model pp-doclayoutv4   # one model
just models                 # all of them
```

You need Python 3. A model that is converted also needs Docker with buildx, on
amd64.

The files go to `${XDG_CACHE_HOME:-~/.cache}/model-servers/models/<name>/`; set
`MODELS_DIR` for another folder outside the repository. Beside the model files
are `SHA256SUMS` and the licence texts.

- Every download is of one revision, and its size and SHA-256 are checked. A
  file that fails the check is not kept under its name.
- A download that stops goes on from where it was at the next run.
- A second run hashes the files again, and downloads and converts nothing.
- No code from a model repository is run.

A converted model keeps its source files in `<name>/source/`. You can delete
them; they are fetched again only if the result is missing.

## Conversion

The maker of `bge-reranker-v2-m3` publishes it for Transformers (safetensors),
which llama.cpp does not read, so it is converted here. The recipe is
[`models/bge-reranker-v2-m3/`](../models/bge-reranker-v2-m3): llama.cpp at the
commit of tag b13712, Python packages with their hashes, a base image by digest.
The conversion runs without network, and the result must have the size and
SHA-256 of the list.

## Add or change a model by hand

1. Choose the model. Read its licence, not only the tag on its page.
2. Write its entry in `models/models.json`. Use the full commit of the
   repository, never a branch. `https://huggingface.co/api/models/<repo>/tree/<revision>`
   gives the size of each file and, as `lfs.oid`, the SHA-256 of large files.
   For a small file, download it at that revision and run `sha256sum`.
3. Put the licence text in a `LICENSES/` directory and name it in the entry.
4. If a Dockerfile downloads the model, change its `ARG` values too and name
   them under `pins`. `python3 -I scripts/models.py check` says when the two
   differ, and so does `just lint`.
5. Run `just model <name>`.

For a converted model, the SHA-256 of the result is not known before the first
run. Put 64 zeros and size 1, run it, and read both numbers in the error. The
result is left as `<file>.rejected`: check it, run the conversion again to see
that it gives the same bytes, and only then write the numbers into the list.

After a change to a recipe, do the same: its old numbers no longer count.
Renovate is off for `models/`, so that a recipe does not change by itself.

## Licences

| model | licence | text here |
|---|---|---|
| `whisper-large-v3-turbo` | MIT (OpenAI) | [`Whisper-model-OpenAI-MIT.txt`](../whisper/LICENSES/Whisper-model-OpenAI-MIT.txt) |
| `silero-vad` | MIT | [`Silero-VAD-MIT.txt`](../whisper/LICENSES/Silero-VAD-MIT.txt) |
| `gigaam-multilingual-v2` | MIT | [`GigaAM-MIT.txt`](../gigaam/LICENSES/GigaAM-MIT.txt) |
| `embeddinggemma-2`, `qwen3-vl-2b`, `paddleocr-vl-1.8`, `pp-doclayoutv4`, `bge-reranker-v2-m3` | Apache 2.0 | [`Apache-2.0.txt`](../layout/LICENSES/Apache-2.0.txt) |

The Apache 2.0 models name their licence on their model cards; the repositories
have no licence file, so the text here is the standard one. The licence of a
model says nothing about the data it was trained on.
