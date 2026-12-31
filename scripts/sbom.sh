#!/bin/sh
# sbom.sh <release>: a CycloneDX list, on stdout, of what a scanner of Debian
# packages does not see in the whisper-server image. Versions and sums come from
# the files that the build uses.
set -eu
cd "$(dirname "$0")/.."
release=$1
arg() { sed -n "s/^ARG $1=//p" whisper/Dockerfile | head -n1; }

nvidia() { # nvidia <library> <package>
	version=$(sed -n "s/.*  $2_\([^_]*\)_.*/\1/p" whisper/cuda/packages.sha256)
	[ -n "$version" ] || { echo "sbom: no package $2" >&2; exit 1; }
	jq -n --arg n "$1" --arg v "$version" --arg p "$2" \
		'{type: "library", name: $n, version: $v, description: ("from NVIDIA package " + $p),
		  licenses: [{license: {name: "NVIDIA CUDA Toolkit EULA"}}]}'
}
part() { # part <name> <version> <licence> [sha256]
	[ -n "$2" ] || { echo "sbom: no version of $1" >&2; exit 1; }
	jq -n --arg n "$1" --arg v "$2" --arg l "$3" --arg h "${4:-}" \
		'{type: "library", name: $n, version: $v, licenses: [{license: {id: $l}}]}
		 + if $h == "" then {} else {hashes: [{alg: "SHA-256", content: $h}]} end'
}

components=$(
	part whisper.cpp "$(arg WHISPER_VERSION)+$(arg WHISPER_COMMIT)" MIT |
		jq '. + {description: "changed by whisper/require-gpu.patch and whisper/uploads.patch"}'
	part FFmpeg "$(arg FFMPEG_VERSION)" LGPL-2.1-or-later "$(arg FFMPEG_SHA256)"
	part whisper-large-v3-turbo-q5_0 "$(arg MODEL_REV)" MIT "$(arg MODEL_SHA256)"
	part silero-vad "$(arg VAD_REV)" MIT "$(arg VAD_SHA256)"
	nvidia libcudart cuda-cudart-13-2
	nvidia libcublas libcublas-13-2
	nvidia libcublasLt libcublas-13-2
)
echo "$components" | jq -s --arg r "$release" \
	'{bomFormat: "CycloneDX", specVersion: "1.5", version: 1,
	  metadata: {component: {type: "container", name: "whisper-server", version: $r}},
	  components: .}'
