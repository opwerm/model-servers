#!/bin/bash
# The checks that need the image: its user and files, the tests, and the server
# on a page that is drawn here. It runs inside the `smoke` stage of the
# Dockerfile, without a network.
set -euo pipefail

fail() { echo "smoke: FAIL: $*" >&2; exit 1; }

[ "$(id -u):$(id -g)" = 65532:65532 ] || fail "runs as $(id -u):$(id -g), not 65532:65532"

# Directories that only root can list make find fail; they hold no programs.
special=$(find / -xdev -type f -perm /6000 2>/dev/null || true)
[ -z "$special" ] || fail "setuid or setgid: $special"

# mode and owner: nothing here can be changed by the user that runs it.
expect() {
	got=$(stat -c '%a %u:%g' "$1") || fail "$1 is missing"
	[ "$got" = "$2 0:0" ] || fail "$1 is $got, not $2 0:0"
}
expect /models 755
expect /models/inference.onnx 444
writable=$(find /opt /models /licenses -perm /022)
[ -z "$writable" ] || fail "writable by others: $writable"

echo "${MODEL_SHA256:?}  /models/inference.onnx" | sha256sum --strict -c - || fail "the model is not the pinned one"

for name in README.md model-servers-MIT.txt Apache-2.0.txt onnxruntime-MIT.txt onnxruntime-ThirdPartyNotices.txt; do
	[ -s "/licenses/$name" ] || fail "licence text /licenses/$name is missing"
done

PYTHONPATH=/opt/site:/opt/layout python3 /smoke/test.py || fail "tests"
python3 /smoke/smoke.py /opt/layout/server.py || fail "server"

echo "smoke: all passed"
