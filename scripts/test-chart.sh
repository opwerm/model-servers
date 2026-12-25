#!/bin/sh
# helm lint and checks of the rendered chart. Needs helm; run from anywhere.
# With an argument, also writes the rendered manifests there (for kubeconform).
set -eu
cd "$(dirname "$0")/.."
chart=whisper/chart
out=${1:-$(mktemp -d)}
mkdir -p "$out"

fail() { echo "test-chart: FAIL: $*" >&2; exit 1; }
has() { grep -qF -- "$2" "$out/$1.yaml" || fail "$1: no '$2'"; }
hasnot() { ! grep -qF -- "$2" "$out/$1.yaml" || fail "$1: has '$2'"; }

helm lint --strict "$chart"
helm lint --strict "$chart" -f "$chart/examples/jetson-orin.yaml"
helm template t "$chart" >"$out/default.yaml"
helm template t "$chart" -f "$chart/examples/jetson-orin.yaml" >"$out/orin.yaml"
helm template t "$chart" --set image.digest=sha256:0000000000000000000000000000000000000000000000000000000000000000 \
	--set image.tag=v1 >"$out/digest.yaml"

# Closed by default, both ways.
has default "ingress: []"
has default "egress: []"
hasnot default "runtimeClassName"
hasnot default "nodeSelector"
has default "readOnlyRootFilesystem: true"
has default "automountServiceAccountToken: false"
has default "sizeLimit: 128Mi"
has default "startupProbe"
has default 'image: "ghcr.io/opwerm/whisper-server:dev"'
# The example names its clients and its node.
hasnot orin "ingress: []"
has orin "app: my-client"
has orin "runtimeClassName: nvidia"
has orin "kubernetes.io/hostname: my-orin"
has digest 'image: "ghcr.io/opwerm/whisper-server:v1@sha256:0000'
# Groups are added only when asked for; the user stays.
hasnot default "supplementalGroups"
has orin "supplementalGroups:"
has orin "- 26"
has orin "runAsUser: 65532"
has orin "runAsNonRoot: true"
helm template t "$chart" --set podSecurityContext.runAsUser=0 --set podSecurityContext.runAsNonRoot=false \
	>"$out/override.yaml"
has override "runAsUser: 65532"
hasnot override "runAsUser: 0"
hasnot override "runAsNonRoot: false"
echo "test-chart: passed"
