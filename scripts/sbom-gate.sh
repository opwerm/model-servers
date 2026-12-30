#!/bin/sh
# sbom-gate.sh <release> <whisper's built.cdx.json>: a CycloneDX list, on
# stdout, of what a scanner of Debian packages does not see, or does not name in
# full, in the model-gate image. The second argument is that list of the released
# whisper-server image that gate/Dockerfile takes its parts from: it names the
# bytes that are in this image. Its models are not in this image. Fails when the
# FFmpeg source that this release would carry is not the one of that binary.
set -eu
cd "$(dirname "$0")/.."
release=$1
whisper=$2
arg() { sed -n "s/^ARG $1=//p" gate/Dockerfile | head -n1; }

part() { # part <name> <version> <licence>
	[ -n "$2" ] || { echo "sbom: no version of $1" >&2; exit 1; }
	jq -n --arg n "$1" --arg v "$2" --arg l "$3" \
		'{type: "library", name: $n, version: $v, licenses: [{license: {id: $l}}]}'
}

ffmpeg=$(arg FFMPEG_SHA256)
jq -e --arg h "$ffmpeg" \
	'any(.components[]; .name == "FFmpeg" and any(.hashes[]?; .content == $h))' "$whisper" >/dev/null || {
	echo "sbom: the whisper image's FFmpeg is not the one of ARG FFMPEG_SHA256 in gate/Dockerfile" >&2
	exit 1
}
taken=$(jq -e '[.components[] | select(.name | test("^(whisper\\.cpp|FFmpeg|libcu.*)$"))]
	| if length == 5 then .[] else error("not the five parts that are taken") end' "$whisper")

components=$(
	echo "$taken"
	part llama.cpp "$(arg LLAMA_CPP_BUILD)+$(arg LLAMA_CPP_COMMIT)" MIT
	part llama-swap "$(arg LLAMA_SWAP_VERSION)+$(arg LLAMA_SWAP_COMMIT)" MIT |
		jq '. + {description: "built without its web page"}'
	part kelindar/event 1.5.2 MIT | jq '. + {description: "changed, inside llama-swap (internal/event)"}'
)
echo "$components" | jq -s --arg r "$release" \
	'{bomFormat: "CycloneDX", specVersion: "1.5", version: 1,
	  metadata: {component: {type: "container", name: "model-gate", version: $r}},
	  components: .}'
