#!/bin/sh
# sbom-gate.sh <release> <whisper's built.cdx.json> <gigaam-cuda's>: a CycloneDX
# list, on stdout, of what a scanner of Debian packages does not see, or does not
# name in full, in the model-gate image. The other arguments are those lists of
# the released images that gate/Dockerfile takes its parts from: they name the
# bytes that are in this image. Their models are not in this image, but for
# gigaam-server's voice detector. Fails when the FFmpeg source that this release
# would carry is not the one of those binaries.
set -eu
cd "$(dirname "$0")/.."
release=$1
whisper=$2
gigaam=$3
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

# gigaam-server's own: its FFmpeg is a second binary, built from the same source.
# CCCL is named once, here: it is compiled into all three engines.
jq -e --arg h "$ffmpeg" \
	'any(.components[]; .name == "FFmpeg" and any(.hashes[]?; .content == $h))' "$gigaam" >/dev/null || {
	echo "sbom: the GigaAM image's FFmpeg is not the one of ARG FFMPEG_SHA256 in gate/Dockerfile" >&2
	exit 1
}
taken_gigaam=$(jq -e '[.components[] | select(.name | test("^(transcribe\\.cpp|ggml-silero.*|FFmpeg|CCCL)$"))]
	| if length == 4 then .[] else error("not the four parts that are taken") end
	| if .name == "FFmpeg" then . + {description: "gigaam-server'\''s own build, /opt/gigaam/ffmpeg"} else . end' "$gigaam")

components=$(
	echo "$taken"
	echo "$taken_gigaam"
	part llama.cpp "$(arg LLAMA_CPP_BUILD)+$(arg LLAMA_CPP_COMMIT)" MIT
	part llama-swap "$(arg LLAMA_SWAP_VERSION)+$(arg LLAMA_SWAP_COMMIT)" MIT |
		jq '. + {description: "built without its web page"}'
	part kelindar/event 1.5.2 MIT | jq '. + {description: "changed, inside llama-swap (internal/event)"}'
)
echo "$components" | jq -s --arg r "$release" \
	'{bomFormat: "CycloneDX", specVersion: "1.5", version: 1,
	  metadata: {component: {type: "container", name: "model-gate", version: $r}},
	  components: .}'
