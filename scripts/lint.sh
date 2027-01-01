#!/bin/sh
# Every check that needs no build, with tools from pinned images; CI and
# `just lint` run this. Needs Docker.
set -eu
cd "$(dirname "$0")/.."

# renovate: datasource=docker depName=hadolint/hadolint
hadolint=hadolint/hadolint:v2.14.0@sha256:27086352fd5e1907ea2b934eb1023f217c5ae087992eb59fde121dce9c9ff21e
# renovate: datasource=docker depName=rhysd/actionlint
actionlint=rhysd/actionlint:1.7.12@sha256:b1934ee5f1c509618f2508e6eb47ee0d3520686341fec936f3b79331f9315667
# renovate: datasource=docker depName=koalaman/shellcheck
shellcheck=koalaman/shellcheck:v0.11.0@sha256:61862eba1fcf09a484ebcc6feea46f1782532571a34ed51fedf90dd25f925a8d
# renovate: datasource=docker depName=alpine/helm
helm=alpine/helm:3.19.0@sha256:aef9b56f64e866207d9591d0abd8f6d767b36aadd12edf68f8a719716d9d29c9
# renovate: datasource=docker depName=ghcr.io/yannh/kubeconform
kubeconform=ghcr.io/yannh/kubeconform:v0.7.0@sha256:85dbef6b4b312b99133decc9c6fc9495e9fc5f92293d4ff3b7e1b30f5611823c
# renovate: datasource=docker depName=python
python=python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

run() { docker run --rm -v "$PWD:/src:ro" -w /src "$@"; }

echo "== hadolint";   run "$hadolint" hadolint whisper/Dockerfile layout/Dockerfile gate/Dockerfile gigaam/Dockerfile \
	gigaam/Dockerfile.cuda models/bge-reranker-v2-m3/Dockerfile
echo "== actionlint"; run "$actionlint" -color
echo "== shellcheck"; run "$shellcheck" scripts/*.sh whisper/smoke.sh whisper/no-gpu-test.sh \
	whisper/make-audio.sh whisper/requests-test.sh layout/smoke.sh \
	gate/smoke.sh gate/test/run.sh gigaam/smoke.sh gigaam/make-audio.sh gigaam/nvidia/smoke.sh \
	gigaam/nvidia/no-gpu-test.sh
echo "== gate copies"; sh scripts/test-gate-copies.sh
echo "== gigaam copies"; sh scripts/test-gigaam-copies.sh
echo "== release gate"; bash scripts/test-release-gate.sh
echo "== push"; sh scripts/test-push.sh
echo "== model list"; run "$python" python3 -I scripts/models.py check
echo "== model tool"; run "$python" python3 -I scripts/test_models.py
echo "== model packages"; run "$python" python3 -I scripts/test_package_models.py

echo "== chart"
rendered=$(mktemp -d)
trap 'rm -rf "$rendered"' EXIT
chmod 0777 "$rendered"
run -v "$rendered:/out" --user "$(id -u):$(id -g)" -e HOME=/tmp --entrypoint sh "$helm" scripts/test-chart.sh /out
run -v "$rendered:/out:ro" "$kubeconform" -strict -summary -kubernetes-version 1.34.0 /out
