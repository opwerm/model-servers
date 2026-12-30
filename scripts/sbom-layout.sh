#!/bin/sh
# sbom-layout.sh <release>: a CycloneDX list, on stdout, of what a scanner of
# Debian packages does not see, or does not name in full, in the layout-server
# image. Versions and sums come from the files that the build uses.
set -eu
cd "$(dirname "$0")/.."
release=$1
arg() { sed -n "s/^ARG $1=//p" layout/Dockerfile | head -n1; }

part() { # part <name> <version> <licence> [sha256]
	[ -n "$2" ] || { echo "sbom: no version of $1" >&2; exit 1; }
	jq -n --arg n "$1" --arg v "$2" --arg l "$3" --arg h "${4:-}" \
		'{type: "library", name: $n, version: $v, licenses: [{license: {id: $l}}]}
		 + if $h == "" then {} else {hashes: [{alg: "SHA-256", content: $h}]} end'
}

components=$(
	part PP-DocLayoutV4_onnx "$(arg MODEL_REV)" Apache-2.0 "$(arg MODEL_SHA256)"
	part onnxruntime "$(sed -n 's/^onnxruntime==\([^ ]*\).*/\1/p' layout/requirements.txt)" MIT |
		jq '. + {description: "the wheel from PyPI; code of others in it: /licenses/onnxruntime-ThirdPartyNotices.txt"}'
	part PaddleX "$(sed -n 's/^Changed from PaddleX \([0-9.]*[0-9]\).*/\1/p' layout/pieces.py)" Apache-2.0 |
		jq '. + {description: "only the code in layout/pieces.py, changed"}'
)
echo "$components" | jq -s --arg r "$release" \
	'{bomFormat: "CycloneDX", specVersion: "1.5", version: 1,
	  metadata: {component: {type: "container", name: "layout-server", version: $r}},
	  components: .}'
