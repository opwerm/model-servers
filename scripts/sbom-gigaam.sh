#!/bin/sh
# sbom-gigaam.sh <release>: a CycloneDX list, on stdout, of what a scanner of
# Debian packages does not see in the gigaam-server image. Versions and sums
# come from the Dockerfile that builds it.
set -eu
cd "$(dirname "$0")/.."
release=$1
arg() { sed -n "s/^ARG $1=//p" gigaam/Dockerfile | head -n1; }

part() { # part <name> <version> <licence> [sha256]
	[ -n "$2" ] || { echo "sbom: no version of $1" >&2; exit 1; }
	jq -n --arg n "$1" --arg v "$2" --arg l "$3" --arg h "${4:-}" \
		'{type: "library", name: $n, version: $v, licenses: [{license: {id: $l}}]}
		 + if $h == "" then {} else {hashes: [{alg: "SHA-256", content: $h}]} end'
}

components=$(
	part gigaam-multilingual-v2-e2e-rnnt-Q8_0.gguf "$(arg MODEL_REV)" MIT "$(arg MODEL_SHA256)"
	part ggml-silero-v6.2.0.bin "$(arg VAD_REV)" MIT "$(arg VAD_SHA256)"
	part FFmpeg "$(arg FFMPEG_VERSION)" LGPL-2.1-or-later "$(arg FFMPEG_SHA256)"
	part transcribe.cpp "$(arg TRANSCRIBE_VERSION)" MIT |
		jq --arg c "$(arg TRANSCRIBE_COMMIT)" '. + {description: ("with its ggml, miniz and other code (/licenses), commit " + $c)}'
)
echo "$components" | jq -s --arg r "$release" \
	'{bomFormat: "CycloneDX", specVersion: "1.5", version: 1,
	  metadata: {component: {type: "container", name: "gigaam-server", version: $r}},
	  components: .}'
