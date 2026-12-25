#!/bin/sh
# oci-sbom.sh <image.oci.tar> <out.json>: takes the SPDX SBOM that BuildKit
# attached to the image out of the OCI archive. Fails if there is not one.
set -eu
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
tar -xf "$1" -C "$tmp"

blob() { echo "$tmp/blobs/sha256/${1#sha256:}"; }
index=$(jq -r '.manifests[0].digest' "$tmp/index.json")
found=
for manifest in $(jq -r '.manifests[] | select(.annotations["vnd.docker.reference.type"] == "attestation-manifest") | .digest' "$(blob "$index")"); do
	for layer in $(jq -r '.layers[] | select(.annotations["in-toto.io/predicate-type"] == "https://spdx.dev/Document") | .digest' "$(blob "$manifest")"); do
		jq .predicate "$(blob "$layer")" >"$2"
		found=1
	done
done
[ -n "$found" ] || { echo "oci-sbom: no SPDX SBOM in $1" >&2; exit 1; }
