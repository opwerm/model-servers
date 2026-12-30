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
# The test runs the llama-swap that the image holds, built for the other machine.
grep -q '^ARG LLAMA_SWAP_VERSION=' gate/Dockerfile || bad=1
[ "$bad" = 0 ] && echo "gate copies: passed"
exit "$bad"
