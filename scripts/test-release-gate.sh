#!/bin/bash
# The release gate on a made-up image: it passes a good one and fails each
# kind of bad one. No Docker, no NVIDIA files.
set -euo pipefail

gate=$(cd "$(dirname "$0")" && pwd)/release-gate.sh
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

make_image() {
	rm -rf "$work/image" "$work/ref"
	mkdir -p "$work/image/licenses" "$work/image/opt/cuda/lib" "$work/image/usr/lib" "$work/ref"
	for f in NVIDIA.md NVIDIA-CUDA-EULA.txt README.md model-servers-MIT.txt whisper.cpp-MIT.txt \
		whisper-server-third-party.txt Whisper-model-OpenAI-MIT.txt Silero-VAD-MIT.txt \
		FFmpeg-LGPL-2.1.txt FFmpeg-LICENSE.md; do
		echo text >"$work/image/licenses/$f"
	done
	: >"$work/ref/shipped.sha256"
	: >"$work/ref/all.sha256"
	for lib in libcudart libcublas libcublasLt libcufft; do
		head -c 8192 /dev/urandom >"$work/$lib"
		sum=$(sha256sum "$work/$lib" | cut -d' ' -f1)
		echo "$sum pkg/$lib.so" >>"$work/ref/all.sha256"
		[ "$lib" = libcufft ] && continue
		cp "$work/$lib" "$work/image/opt/cuda/lib/$lib.so.13"
		echo "$sum  $lib.so.13" >>"$work/ref/shipped.sha256"
	done
}

expect() { # expect pass|fail <name>
	if bash "$gate" "$work/image" "$work/ref" >"$work/log" 2>&1; then got=pass; else got=fail; fi
	if [ "$got" != "$1" ]; then
		cat "$work/log" >&2
		echo "test-release-gate: $2: expected $1, got $got" >&2
		exit 1
	fi
	echo "ok: $2"
}

make_image
expect pass "a good image"
rm "$work/image/licenses/NVIDIA.md"
expect fail "a licence is missing"
make_image
echo x >>"$work/image/opt/cuda/lib/libcublas.so.13"
expect fail "a changed NVIDIA library"
make_image
echo x >"$work/image/usr/lib/libcuda.so.1"
expect fail "libcuda.so.1 is in the image"
make_image
cp "$work/libcufft" "$work/image/usr/lib/renamed.so"
expect fail "a renamed NVIDIA file"
make_image
echo x >"$work/image/opt/cuda/lib/other.so"
expect fail "something else in /opt/cuda"
# An image that names its own licence texts.
make_image
rm "$work/image/licenses/whisper.cpp-MIT.txt"
LICENCE_TEXTS="NVIDIA.md NVIDIA-CUDA-EULA.txt own.txt" expect fail "one of its own licences is missing"
echo text >"$work/image/licenses/own.txt"
LICENCE_TEXTS="NVIDIA.md NVIDIA-CUDA-EULA.txt own.txt" expect pass "an image with its own licences"
