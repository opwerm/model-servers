# Licences of what is in the gigaam-server image

All of it is open source. "FFmpeg" and "Silero VAD" texts are those of
[`whisper/LICENSES/`](../../whisper/LICENSES/README.md) in the repository; the
image has them in `/licenses` beside the others.

| what | licence | text |
|---|---|---|
| the files of this repository (Dockerfile, chart, `server.py`, `pieces.py`, scripts, documents) | MIT | `model-servers-MIT.txt` in the image, [LICENSE](../../LICENSE) in the repository |
| `ffmpeg`, built from the unchanged FFmpeg release | LGPL 2.1 or later | `FFmpeg-LGPL-2.1.txt`, `FFmpeg-LICENSE.md` |
| transcribe.cpp, unchanged (`libtranscribe` and its Python binding) | MIT | [transcribe.cpp-MIT.txt](transcribe.cpp-MIT.txt) |
| ggml, as transcribe.cpp carries it (with its own patches) | MIT | [ggml-MIT.txt](ggml-MIT.txt) |
| code of others in those libraries: tinyBLAS (Mozilla), YaRN, miniz | MIT | [tinyBLAS-MIT.txt](tinyBLAS-MIT.txt), [yarn-MIT.txt](yarn-MIT.txt), [miniz-MIT.txt](miniz-MIT.txt) |
| a logarithm ported from Sleef, in `libtranscribe` | BSL 1.0 | [Sleef-BSL-1.0.txt](Sleef-BSL-1.0.txt) |
| vector exponential and logarithm adapted from Arm Optimized Routines, in ggml | MIT (of "MIT OR Apache-2.0 WITH LLVM-exception") | [Arm-optimized-routines-MIT.txt](Arm-optimized-routines-MIT.txt) |
| tables made from the Unicode Character Database, in `libtranscribe` | Unicode License v3 | [Unicode-3.0.txt](Unicode-3.0.txt) |
| parts ported from Silero VAD and llama.cpp into `libtranscribe` | MIT | `Silero-VAD-MIT.txt`; llama.cpp's notice is ggml's |
| the speech model, GigaAM Multilingual v2 e2e RNNT, converted to GGUF (Q8_0) | MIT, **see below** | [GigaAM-MIT.txt](GigaAM-MIT.txt) |
| the voice activity model, Silero VAD 6.2.0, as ggml-org converted it | MIT | `Silero-VAD-MIT.txt` |
| Debian 13 and its packages: Python (PSF), glibc (LGPL) and others | each package's own | `/usr/share/doc/*/copyright` in the image |

## The model's licence

- The original,
  [`ai-sage/GigaAM-Multilingual-v2`](https://huggingface.co/ai-sage/GigaAM-Multilingual-v2)
  (revision `c21483b5`, the one converted), has a `LICENSE` file: MIT, the text
  in [GigaAM-MIT.txt](GigaAM-MIT.txt).
- The conversion,
  [`handy-computer/gigaam-multilingual-v2-e2e-rnnt-gguf`](https://huggingface.co/handy-computer/gigaam-multilingual-v2-e2e-rnnt-gguf),
  names MIT **only as a tag** and in its card ("inherited from the base
  model"); it has no licence file.
- Neither says anything about the terms of the data the model was trained on.

## Sources

A release carries the FFmpeg source tarball, the recipe, and
`debian-sources.tar`: the Debian source package of **every** Debian package in
the image, GPL and LGPL ones among them, in the version that the image holds,
and of the sources that Debian names as built into one of them (`Built-Using`)
(the `source` target of the Dockerfile,
[`scripts/debian-sources.sh`](../../scripts/debian-sources.sh)). Its
`debian/packages.list` names them. If the two architectures of an image hold
different packages, there is one such file for each.
