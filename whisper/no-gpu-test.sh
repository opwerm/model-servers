#!/bin/bash
# no-gpu-test.sh <whisper-server> <tiny model>: require-gpu.patch, on a build of
# the same sources without CUDA, where there is never a GPU. It runs in the
# `no-gpu-test` stage of the Dockerfile; nothing of NVIDIA's is there.
set -euo pipefail

server=$1
model=$2
url=http://127.0.0.1:8080
work=$(mktemp -d)
pid=
trap '[ -z "$pid" ] || kill "$pid" 2>/dev/null || true; rm -rf "$work"' EXIT

fail() {
	cat "$work/out" "$work/err" >&2
	echo "no-gpu-test: FAIL: $*" >&2
	exit 1
}

# Without --no-gpu: exit 3, the reason on stderr, and never listening.
status=0
timeout 60 "$server" --host 127.0.0.1 --port 8080 --model "$model" \
	>"$work/out" 2>"$work/err" || status=$?
[ "$status" -eq 3 ] || fail "without --no-gpu: exit status $status, not 3"
grep "no usable GPU .* not falling back to the CPU" "$work/err" || fail "no message on stderr"
! grep -q "listening at" "$work/out" "$work/err" || fail "it listened"
echo "ok: without --no-gpu the server does not start"

# With --no-gpu: it starts, and POST /load loads again.
"$server" --host 127.0.0.1 --port 8080 --model "$model" --no-gpu \
	>"$work/out" 2>"$work/err" &
pid=$!
health() {
	got=$(curl -fsS --retry 30 --retry-delay 1 --retry-connrefused "$url/health") || fail "/health: no answer"
	[ "$got" = '{"status":"ok"}' ] || fail "/health says $got"
}
health
curl -fsS -F "model=$model" "$url/load" >/dev/null || fail "POST /load failed"
health
echo "ok: with --no-gpu the server starts, /health says ok, also after /load"
