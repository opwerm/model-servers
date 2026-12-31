#!/bin/sh
# sbom-gigaam-cuda.sh <release>: a CycloneDX list, on stdout, of what a scanner
# of Debian packages does not see in the gigaam-server-cuda image. Versions and
# sums come from the files that the build uses.
set -eu
cd "$(dirname "$0")/.."
release=$1
arg() { sed -n "s/^ARG $1=//p" gigaam/Dockerfile.cuda | head -n1; }

nvidia() { # nvidia <library> <package>
	version=$(sed -n "s|.*  sbsa/$2_\([^_]*\)_.*|\1|p" gigaam/nvidia/packages.sha256)
	[ -n "$version" ] || { echo "sbom: no package $2" >&2; exit 1; }
	jq -n --arg n "$1" --arg v "$version" --arg p "$2" \
		'{type: "library", name: $n, version: $v, description: ("from NVIDIA package " + $p),
		  licenses: [{license: {name: "NVIDIA CUDA Toolkit EULA"}}]}'
}

# NVIDIA's CCCL: headers of it are compiled into the engine's libggml-cuda.so.
cccl() {
	version=$(arg CCCL_LICENSE_URL | sed -n 's|.*/cccl/v\([0-9.]*\)/LICENSE$|\1|p')
	[ -n "$version" ] || { echo "sbom: no version of CCCL" >&2; exit 1; }
	jq -n --arg v "$version" \
		'{type: "library", name: "CCCL", version: $v,
		  description: "Thrust, CUB and libcu++ of NVIDIA, compiled in from their headers",
		  licenses: [{expression: "Apache-2.0 AND Apache-2.0 WITH LLVM-exception AND BSD-3-Clause"}]}'
}

# The models, FFmpeg and transcribe.cpp are those of the processor image
# (scripts/test-gigaam-copies.sh holds the pins together).
components=$(
	sh scripts/sbom-gigaam.sh "$release" | jq '.components[]'
	nvidia libcudart cuda-cudart-13-2
	nvidia libcublas libcublas-13-2
	nvidia libcublasLt libcublas-13-2
	cccl
)
echo "$components" | jq -s --arg r "$release" \
	'{bomFormat: "CycloneDX", specVersion: "1.5", version: 1,
	  metadata: {component: {type: "container", name: "gigaam-server-cuda", version: $r}},
	  components: .}'
