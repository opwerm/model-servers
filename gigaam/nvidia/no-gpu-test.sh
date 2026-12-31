#!/bin/bash
# no-gpu-test.sh <words of the refusal>: cuda.py, where there is no GPU. It runs
# in two stages of Dockerfile.cuda: `no-gpu-test`, on an engine built without
# CUDA, and `smoke`, on the image itself without the node's driver. It must end
# with an error that says why, and /health must never say ok.
set -euo pipefail

why=$1
url=http://127.0.0.1:8080
work=$(mktemp -d)
pid=
trap '[ -z "$pid" ] || kill "$pid" 2>/dev/null || true; rm -rf "$work"' EXIT

fail() {
	cat "$work/err" >&2
	echo "no-gpu-test: FAIL: $*" >&2
	exit 1
}

python3 /opt/gigaam/cuda.py --listen 127.0.0.1:8080 >"$work/err" 2>&1 &
pid=$!
for _ in $(seq 1200); do
	kill -0 "$pid" 2>/dev/null || break
	# /health answers 503 until a model is loaded: it must not get further.
	if command -v curl >/dev/null && curl -fsS -m 1 "$url/health" >/dev/null 2>&1; then
		fail "/health says ok"
	fi
	sleep 0.5
done
kill -0 "$pid" 2>/dev/null && fail "it did not end"
status=0
wait "$pid" || status=$?
pid=
[ "$status" -eq 1 ] || fail "exit status $status, not 1"
grep -F "cannot run on CUDA, and does not run on the processor instead" "$work/err" || fail "no message"
grep -qF -- "$why" "$work/err" || fail "the message does not say '$why'"
! grep -q "^ready " "$work/err" || fail "it got ready"
echo "ok: without a GPU the server does not start"
