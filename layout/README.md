# layout-server

Finds the blocks of a scanned page and their reading order with
[PP-DocLayoutV4](https://huggingface.co/PaddlePaddle/PP-DocLayoutV4_onnx), so
that a small vision model can read a page block by block. It runs on the
processor, on amd64 and arm64; no GPU. The model is in the image.

It does what the PaddleOCR-VL 1.8 pipeline of PaddleX does before the reading,
without Paddle, PaddleX or OpenCV.

## Use

`POST /v1/layout`, the body is the picture itself (`Content-Type: image/png` or
`image/jpeg`):

```sh
curl --data-binary @page.png -H 'Content-Type: image/png' localhost:8080/v1/layout
```

```json
{"build": "pp-doclayoutv4-0123456789ab", "width": 1654, "height": 2339,
 "pieces": [{"label": "text", "boxes": [[120, 300, 800, 640]], "aligns": []}]}
```

- `width` and `height` are of the picture **after its EXIF orientation**. Boxes
  are `[x0, y0, x1, y1]` in whole pixels of that picture, `x1` and `y1` not
  included.
- `pieces` are in reading order. A piece with several boxes is one picture made
  of them, one under the other, as `merge_images` of PaddleX does it; `aligns`
  (`left`, `right`, `center`) has one entry fewer than `boxes`.
- All labels are in the answer, pictures too. The client decides what it does
  not read.
- `build` changes when an answer can change: with the model, the code, the
  libraries and the kind of processor. **So the amd64 and the arm64 image of one
  release have different builds.** The release notes name both, and
  `GET /health` answers the one that runs. A client that insists on one build,
  as atoom's `convert/scan-blocks` does, needs servers of one kind of processor.

| status | `{"error": ...}` | when |
|---|---|---|
| 400 | `picture`, `request` | not a PNG or JPEG, damaged, or no `Content-Length` |
| 404 | `unknown` | another path |
| 413 | `too_large` | over 32 MiB or 52,000,000 pixels |
| 503 | `busy` | a page is at work; see `Retry-After` |
| 500 | `failed` | anything else |

`GET /health` answers 200 `{"build": ...}` once the model is loaded, 503 before.

## Options

`--listen host:port` or `--listen unix:/path` (in the image
`0.0.0.0:8080`), `--threads 4`, `--places 1`, `--read-timeout 30`,
`--model /models/inference.onnx`. Settings of the model and their sources:
[`SETTINGS.md`](SETTINGS.md).

**Measured** with v0.1.0-r1 on an RK3588 (four A76 cores, `--threads 4`) on
2026-12-30, 12 public pages of up to 33 million pixels, one at a time: 2.57
seconds a page on average, 2.98 at most, and at most 1107 MiB of memory. A page
of 51.9 million pixels took 3.29 seconds. Not measured: thousands of pages in one
run, and requests at the same time.

## Install

```sh
helm install layout oci://ghcr.io/opwerm/charts/layout-server --version <version> -f my-values.yaml
```

Start from
[`chart/examples/one-client.yaml`](chart/examples/one-client.yaml).

## Release

A tag `layout/v<version>-r<n>` on a commit of `master`, with
`<version>` as in [`VERSION`](VERSION), starts
[`release-layout.yaml`](../.github/workflows/release-layout.yaml):
`git tag layout/v0.1.0-r1 && git push origin layout/v0.1.0-r1`. It builds and
tests the image on an amd64 and an arm64 runner, and publishes one image for
both, the chart, the SBOMs, the source of glibc, the build recipe and
`SHA256SUMS`, with attestations; how to check them is in the
[README](../README.md#releases) of the repository. Image tags never change; a
rebuild is `-r<n+1>`, and a change of the server raises `VERSION`.

## Privacy and limits

- **No login.** Anyone who can connect can use it, so the chart's network policy
  is closed until you name the clients. It connects to nothing.
- The log has status, sizes and time. No text of a page, no names.
- The official ONNX Runtime wheels send usage events to Microsoft by default;
  the image and `server.py` set `ORT_DISABLE_TELEMETRY=1`.
- The boxes are those of the PaddleX pipeline, up to rounding: the resize
  differs from OpenCV's on x86 by one step in a few pixels
  ([`resize.py`](resize.py)).

## Build

`just smoke-layout` builds the image for the machine you are on, runs the tests
and asks the server about a page it draws itself.

Licences of everything in the image: [`LICENSES/`](LICENSES/README.md). The
model's card names Apache 2.0 only as a tag.
