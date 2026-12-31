#!/bin/sh
# gate/Dockerfile takes built parts from the released whisper image and repeats
# a few things of whisper/Dockerfile. They must stay the same.
set -eu
cd "$(dirname "$0")/.."

# A build stage without its comments and blank lines.
stage() { # stage <name> <Dockerfile>
	awk -v name="$1" '/^FROM /{on = ($NF == name)} on && !/^#/ && NF' "$2"
}

bad=0
for s in fetch ffmpeg-source toolchain; do
	a=$(stage "$s" whisper/Dockerfile)
	b=$(stage "$s" gate/Dockerfile)
	[ -n "$a" ] && [ "$a" = "$b" ] || { echo "gate copies: stage '$s' differs" >&2; bad=1; }
done
for arg in BASE_IMAGE CUDA_REPO CUDA_KEY_FILE CUDA_SIGNER_FPR FFMPEG_VERSION FFMPEG_SHA256; do
	a=$(grep "^ARG $arg=" whisper/Dockerfile || true)
	b=$(grep "^ARG $arg=" gate/Dockerfile || true)
	[ -n "$a" ] && [ "$a" = "$b" ] || { echo "gate copies: ARG $arg differs" >&2; bad=1; }
done
# The list of built parts (sbom-gate.sh) reads these.
for arg in LLAMA_SWAP_VERSION LLAMA_SWAP_COMMIT; do
	grep -q "^ARG $arg=" gate/Dockerfile || { echo "gate copies: ARG $arg is missing" >&2; bad=1; }
done
# The gate image holds gigaam-server too. NVIDIA's libraries are in it once, from
# the whisper image: both engines must be pinned to the same packages. The
# release-gate stage compares the files as well.
for package in cuda-cudart-13-2 libcublas-13-2; do
	a=$(awk -v p="${package}_" 'index($2, p) == 1 { print $1, $2 }' whisper/cuda/packages.sha256)
	b=$(awk -v p="sbsa/${package}_" 'index($2, p) == 1 { sub("^sbsa/", "", $2); print $1, $2 }' gigaam/nvidia/packages.sha256)
	[ -n "$a" ] && [ "$a" = "$b" ] || { echo "gate copies: whisper and gigaam pin other $package" >&2; bad=1; }
done
# The base image and the sources that the gate's source image holds.
for arg in BASE_IMAGE FFMPEG_VERSION FFMPEG_SHA256; do
	a=$(grep "^ARG $arg=" gigaam/Dockerfile.cuda || true)
	b=$(grep "^ARG $arg=" gate/Dockerfile || true)
	[ -n "$a" ] && [ "$a" = "$b" ] || { echo "gate copies: ARG $arg differs from gigaam's" >&2; bad=1; }
done
[ "$bad" = 0 ] && echo "gate copies: passed"
exit "$bad"
