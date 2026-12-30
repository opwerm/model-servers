#!/bin/sh
# oci-index.sh <out dir> <image.oci.tar>...: joins the images that BuildKit
# wrote, one for each architecture, into one image index, without a registry.
# <out dir> becomes an OCI layout with the index under the name "image"; its
# digest is printed. The manifests are not changed, so their provenance and SBOM
# go with them. Fails unless the images are exactly linux/amd64 and linux/arm64.
set -eu
out=$1
shift
mkdir -p "$out/blobs/sha256"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
: >"$tmp/manifests"

for archive in "$@"; do
	rm -rf "$tmp/in"
	mkdir "$tmp/in"
	tar -xf "$archive" -C "$tmp/in"
	top=$(jq -er '.manifests[0].digest' "$tmp/in/index.json")
	jq -ec '.manifests[]' "$tmp/in/blobs/sha256/${top#sha256:}" >>"$tmp/manifests"
	cp -f "$tmp/in/blobs/sha256/"* "$out/blobs/sha256/"
done

platforms=$(jq -r 'select(.annotations["vnd.docker.reference.type"] != "attestation-manifest")
	| "\(.platform.os)/\(.platform.architecture)"' "$tmp/manifests" | sort | tr '\n' ' ')
[ "$platforms" = "linux/amd64 linux/arm64 " ] || {
	echo "oci-index: expected linux/amd64 and linux/arm64, got: $platforms" >&2
	exit 1
}

jq -cs '{schemaVersion: 2, mediaType: "application/vnd.oci.image.index.v1+json", manifests: .}' \
	"$tmp/manifests" >"$tmp/index"
sum=$(sha256sum "$tmp/index")
sum=${sum%% *}
size=$(wc -c <"$tmp/index")
cp "$tmp/index" "$out/blobs/sha256/$sum"
jq -n --arg d "sha256:$sum" --argjson s "$size" \
	'{schemaVersion: 2, manifests: [{mediaType: "application/vnd.oci.image.index.v1+json",
	  digest: $d, size: $s, annotations: {"org.opencontainers.image.ref.name": "image"}}]}' \
	>"$out/index.json"
echo '{"imageLayoutVersion":"1.0.0"}' >"$out/oci-layout"
echo "sha256:$sum"
