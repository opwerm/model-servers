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
- No code from a model repository is run. llama.cpp's converter would trust
  such code for a tokenizer, so a converted model may list no `.py` and none of
  the usual pickle files, and it is converted without network.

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

## Packages

A model of the list can be released as a public OCI artifact,
`ghcr.io/opwerm/models/<name>`. The releases of this repository say which
packages exist.

The tag is `v<version>-<precision>-r<n>`: the maker's version of the model, the
form of the weights, and the number of the release. A converted model also has
`v<version>-source-r<n>` with the maker's original files. A published tag is
never changed or used again; a repair is `-r<n+1>`.
Pin the digest that the release names, not only the tag.

Each file is one layer, as it is (no tar, no compression), so the digest of the
layer is the SHA-256 of the file, the same as in `models.json`. The licence
texts, `SHA256SUMS` and `NOTICE.md` are layers too. `NOTICE.md` says where the
files come from and whether they were changed; a converted package names the
digest of its originals. The maker's licence applies. There is no guarantee of
any kind.

Fetch one file without tools:

```sh
name=bge-reranker-v2-m3
sum=...    # SHA-256 of the file, from models.json or the release
token=$(curl -s "https://ghcr.io/token?scope=repository:opwerm/models/$name:pull" | jq -r .token)
curl -L -H "Authorization: Bearer $token" -o model.gguf \
  "https://ghcr.io/v2/opwerm/models/$name/blobs/sha256:$sum"
echo "$sum  model.gguf" | sha256sum -c
```

All files, with [oras](https://oras.land) or skopeo, and the check of where the
package was built:

```sh
image=ghcr.io/opwerm/models/<name>:<tag>
oras pull "$image" -o <dir>                # the files under their names
skopeo copy "docker://$image" oci:<dir>    # an OCI layout, files named by digest
gh attestation verify "oci://$image" --repo opwerm/model-servers
```

A package is not for a Kubernetes image volume: fetch its files with oras or
curl.

## Release a package

1. The entry in `models.json` has `package` (a model without it cannot be
   released): `version` (the maker's; if there is
   none, the first 8 digits of the revision), `precision` and `maker`; for a
   converted model also `tool`, `change` and `source_release` (the `n` of the
   package of its originals). Optional: `notes`, lines for `NOTICE.md`, and
   `licence.notice`, the path of the maker's NOTICE file in this repository.
2. Try it: run the workflow `release-model` by hand with the model's name. It
   does all but publish.
3. A converted model: release the originals first,
   `git tag models/<name>/v<version>-source-r1` on `master`, and push the tag.
4. `git tag models/<name>/v<version>-<precision>-r<n>` on `master`, and push it.

A new package is normally public at once; if it is not, make it public in its
settings and run the failed jobs again (all jobs after a day: the built package
is kept that long). The package is there from the push, before the run has
checked it: a package without a published release is not proved, do not use it;
repair with `-r<n+1>`. A converted model can be released when the release of its
originals is published.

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
