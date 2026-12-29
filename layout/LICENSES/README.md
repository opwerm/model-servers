# Licences of what is in the layout-server image

| what | licence | text |
|---|---|---|
| the files of this repository (Dockerfile, chart, `server.py`, `resize.py`, scripts, documents) | MIT | `model-servers-MIT.txt` in the image, [LICENSE](../../LICENSE) in the repository |
| `pieces.py`, **changed from PaddleX 3.8.0** (PaddlePaddle Authors) | Apache 2.0 | [Apache-2.0.txt](Apache-2.0.txt); what was changed is said at the top of the file |
| `resize.py`, written after the resize of OpenCV (no OpenCV code or library is in the image) | MIT; OpenCV is Apache 2.0 | [Apache-2.0.txt](Apache-2.0.txt) |
| the model, PP-DocLayoutV4 as ONNX (PaddlePaddle), unchanged | Apache 2.0, **see below** | [Apache-2.0.txt](Apache-2.0.txt) |
| ONNX Runtime, the unchanged wheel from PyPI | MIT | [onnxruntime-MIT.txt](onnxruntime-MIT.txt) |
| code of others inside ONNX Runtime (among it Eigen, MPL 2.0, unchanged) | MIT, BSD, Apache 2.0, MPL 2.0 and others | `/licenses/onnxruntime-ThirdPartyNotices.txt` in the image, copied from the wheel; it names where each source is |
| Debian 13 and its packages: Python (PSF), NumPy (BSD), Pillow (MIT-CMU), the image libraries, glibc (LGPL) and others | each package's own | `/usr/share/doc/*/copyright` in the image |

## The model's licence

The model card of
[`PaddlePaddle/PP-DocLayoutV4_onnx`](https://huggingface.co/PaddlePaddle/PP-DocLayoutV4_onnx)
says `apache-2.0` **only as a tag**. The repository of the model has **no
licence file** and no copyright notice, and says nothing about the terms of the
data the model was trained on. The text here is the standard Apache 2.0.

## Sources of the LGPL and GPL parts

A release carries the source of the Debian glibc package of the base image and
the recipe (the `source` target of the Dockerfile). The other Debian packages
are unchanged; their sources are on <https://snapshot.debian.org> under the
version that `dpkg -l` shows in the image.
