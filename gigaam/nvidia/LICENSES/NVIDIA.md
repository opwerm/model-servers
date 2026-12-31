# NVIDIA files in the gigaam-server-cuda image: not MIT, not open source

Three files in `/opt/cuda/lib` are NVIDIA's and are **not** covered by the MIT
licence of this repository, nor by any open-source licence:

| file | package of NVIDIA's apt repository for Debian 13, arm64 (sbsa) |
|---|---|
| `libcudart.so.13` | `cuda-cudart-13-2` 13.2.75-1 |
| `libcublas.so.13` | `libcublas-13-2` 13.4.0.1-1 |
| `libcublasLt.so.13` | `libcublas-13-2` 13.4.0.1-1 |

They are distributed under the **NVIDIA CUDA Toolkit End User License
Agreement** (the version of 26 January 2026), which lists these libraries for
Linux in its Attachment A as distributable portions of the SDK:
<https://docs.nvidia.com/cuda/eula/index.html>. The image carries the text as
`/licenses/NVIDIA-CUDA-EULA.txt`, copied unchanged from NVIDIA's own package.

## The conditions, and what this image does about them

The points below are a summary. The agreement itself is what binds.

| agreement | condition | here |
|---|---|---|
| 1.1.2 | the files are part of an application with material functionality of its own | they are used by the speech server, `gigaam-server` |
| 1.1.2 | they are only accessed by that application | do not load them from anything else |
| 1.1.2 | unmodified object files | they are copied byte for byte: not stripped, not patched. A release fails if a sum differs from the file in NVIDIA's package |
| 1.2 | no reverse engineering, no removing of notices | nothing is changed |
| 2.1 | the SDK is licensed to develop applications for use in systems with NVIDIA GPUs only | the image is for a Jetson Orin; do not use it on other hardware |
| 2.3 | not distributed as a stand-alone product | do not extract the files and pass them on |
| 1.1.2 | your terms are consistent with the agreement | by using the image you accept these conditions for these three files |
| — | no suggestion that NVIDIA sponsors or endorses it | it does not: this project is not affiliated with NVIDIA |

If you use the image and cannot accept the agreement, delete it.

If you learn of a use or a copy of these files that breaks these terms, please
report it (see `SECURITY.md` in the repository): the agreement asks the
distributor to notify NVIDIA.

## What is not in the image

`libcuda.so.1`, the driver, comes from your machine (NVIDIA's container
runtime puts it in). No other file of the toolkit is in the image, and none of
NVIDIA's container images is used to build or run it.

The engine's own `libggml-cuda.so`, built here, does hold code from the
toolkit: what NVIDIA's compiler adds to every program it builds, and the code
of the headers of NVIDIA's CCCL (Thrust, CUB, libcu++). CCCL is open source:
its licences are `/licenses/CCCL-LICENSE.txt` in the image (see
[README.md](README.md)).
