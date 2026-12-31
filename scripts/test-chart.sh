#!/bin/sh
# helm lint and checks of the rendered charts. Needs helm; run from anywhere.
# With an argument, also writes the rendered manifests there (for kubeconform).
set -eu
cd "$(dirname "$0")/.."
out=${1:-$(mktemp -d)}
mkdir -p "$out"
zero=sha256:0000000000000000000000000000000000000000000000000000000000000000

fail() { echo "test-chart: FAIL: $*" >&2; exit 1; }
has() { grep -qF -- "$2" "$out/$1.yaml" || fail "$1: no '$2'"; }
hasnot() { ! grep -qF -- "$2" "$out/$1.yaml" || fail "$1: has '$2'"; }

# What every server's chart holds: closed by default both ways, a read-only
# root, no token, probes, and a digest that is used when set.
common() { # common <server> <chart> <default render> <digest render>
	helm lint --strict "$2"
	helm template t "$2" >"$out/$3.yaml"
	helm template t "$2" --set "image.digest=$zero" --set image.tag=v1 >"$out/$4.yaml"
	has "$3" "ingress: []"
	has "$3" "egress: []"
	hasnot "$3" "nodeSelector"
	has "$3" "readOnlyRootFilesystem: true"
	has "$3" "automountServiceAccountToken: false"
	has "$3" "runAsUser: 65532"
	has "$3" "runAsNonRoot: true"
	has "$3" "startupProbe"
	has "$3" "image: \"ghcr.io/opwerm/$1:dev\""
	has "$4" "image: \"ghcr.io/opwerm/$1:v1@sha256:0000"
}

# whisper
chart=whisper/chart
common whisper-server "$chart" default digest
helm lint --strict "$chart" -f "$chart/examples/jetson-orin.yaml"
helm template t "$chart" -f "$chart/examples/jetson-orin.yaml" >"$out/orin.yaml"
hasnot default "runtimeClassName"
has default "sizeLimit: 1536Mi"
# The example names its clients and its node.
hasnot orin "ingress: []"
has orin "app: my-client"
has orin "runtimeClassName: nvidia"
has orin "kubernetes.io/hostname: my-orin"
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

# layout
chart=layout/chart
common layout-server "$chart" layout layout-digest
helm lint --strict "$chart" -f "$chart/examples/one-client.yaml"
helm template t "$chart" -f "$chart/examples/one-client.yaml" >"$out/layout-client.yaml"
hasnot layout-client "ingress: []"
has layout-client "app: my-client"

# gate
chart=gate/chart
common model-gate "$chart" gate gate-digest
helm lint --strict "$chart" -f "$chart/examples/jetson-orin.yaml"
helm template t "$chart" -f "$chart/examples/jetson-orin.yaml" >"$out/gate-orin.yaml"
has gate "type: Recreate"
has gate "replicas: 1"
has gate "terminationGracePeriodSeconds: 60"
has gate '"api_key_file": "/etc/gate-keys/api-key"'
hasnot gate "upstream_key_file"
hasnot gate "path: upstream-key"
has gate "emptyDir: {}"
has gate "sizeLimit: 1536Mi"
hasnot gate "runtimeClassName"
hasnot gate "supplementalGroups"
hasnot gate-orin "ingress: []"
has gate-orin '"upstream_key_file": "/etc/gate-keys/upstream-key"'
has gate-orin "path: upstream-key"
has gate-orin "claimName: my-models"
has gate-orin "mountPath: /models"
has gate-orin "runtimeClassName: nvidia"
has gate-orin "app: my-client"
helm template t "$chart" --set podSecurityContext.runAsUser=0 >"$out/gate-override.yaml"
has gate-override "runAsUser: 65532"
hasnot gate-override "runAsUser: 0"

# gigaam
chart=gigaam/chart
common gigaam-server "$chart" gigaam gigaam-digest
has gigaam "sizeLimit: 1Gi"
helm lint --strict "$chart" -f "$chart/examples/one-client.yaml"
helm template t "$chart" -f "$chart/examples/one-client.yaml" >"$out/gigaam-client.yaml"
hasnot gigaam-client "ingress: []"
has gigaam-client "app: my-client"
# The processor's defaults ask for no GPU.
for word in runtimeClassName supplementalGroups strategy: NVIDIA; do hasnot gigaam "$word"; done
# The CUDA image on an Orin. The digest that the processor release writes into
# the values must not stay on it.
helm lint --strict "$chart" -f "$chart/examples/jetson-orin.yaml"
released=$(mktemp) # as the chart's own values are after a release
printf 'image:\n  digest: "%s"\n' "$zero" >"$released"
helm template t "$chart" -f "$released" -f "$chart/examples/jetson-orin.yaml" >"$out/gigaam-orin.yaml"
rm "$released"
has gigaam-orin 'image: "ghcr.io/opwerm/gigaam-server-cuda:v0.1.0-r1"'
has gigaam-orin "runtimeClassName: nvidia"
has gigaam-orin "- 26"
has gigaam-orin "runAsUser: 65532"
has gigaam-orin "type: Recreate"
has gigaam-orin "memory: 2Gi"
hasnot gigaam-orin "ingress: []"

echo "test-chart: passed"
