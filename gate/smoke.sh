#!/bin/bash
# The checks that need the image's own user. It runs inside the `smoke` stage of
# the Dockerfile. It starts the gate and asks for its health, and at the end
# (smoke-gigaam.sh) asks a gigaam model, whose engine cannot load here. No
# code of NVIDIA's runs.
set -euo pipefail

fail() { echo "smoke: FAIL: $*" >&2; exit 1; }

[ "$(id -u):$(id -g)" = 65532:65532 ] || fail "runs as $(id -u):$(id -g), not 65532:65532"

special=$(find /usr/local/bin /opt /licenses -perm /6000)
[ -z "$special" ] || fail "setuid or setgid: $special"

# mode and owner: nothing here can be changed by the user that runs it.
expect() {
	got=$(stat -c '%a %u:%g' "$1") || fail "$1 is missing"
	[ "$got" = "$2 0:0" ] || fail "$1 is $got, not $2 0:0"
}
expect /usr/local/bin/gate-start 755
expect /usr/local/bin/llama-swap 755
expect /usr/local/bin/ffmpeg 755
expect /opt/llama/llama-server 755
expect /opt/whisper/whisper-server 755
writable=$(find /opt /licenses -type f -perm /022)
[ -z "$writable" ] || fail "writable by others: $writable"
[ ! -e /models ] || fail "the image holds /models"

for f in llama.cpp-MIT.txt llama-server-third-party.txt llama-swap-MIT.txt \
	llama-swap-third-party.txt Go-BSD-3-Clause.txt; do
	[ -s "/licenses/$f" ] || fail "licence text /licenses/$f is missing"
done

# Settings that cannot be read stop the start with one line.
status=0
said=$(gate-start -settings /tmp/nothing.json 2>&1) || status=$?
[ "$status" = 2 ] || fail "no settings: exit $status, not 2"
[ "$(wc -l <<<"$said")" = 1 ] || fail "no settings: more than one line"

# Made-up settings and a made-up model file: llama-swap takes what gate-start
# writes for it, and answers. No request asks for the model.
printf 'example' >/tmp/key
printf 'not a model' >/tmp/example.gguf
cat >/tmp/settings.json <<'EOF'
{
  "listen": "127.0.0.1:8080",
  "usable_mib": 100,
  "api_key_file": "/tmp/key",
  "models": [{"name": "example", "engine": "llama", "args": ["--model", "/tmp/example.gguf"],
              "memory_mib": 100, "memory_source": "example"}],
  "sets": [["example"]]
}
EOF
gate-start -settings /tmp/settings.json 2>/tmp/gate.log &
gate=$!
answer=
for _ in $(seq 100); do
	if { exec 3<>/dev/tcp/127.0.0.1/8080; } 2>/dev/null; then
		printf 'GET /health HTTP/1.0\r\n\r\n' >&3
		read -r answer <&3 || true
		exec 3>&-
		break
	fi
	sleep 0.1
done
kill "$gate" 2>/dev/null || true
wait "$gate" || true
case $answer in
*" 200 "*) ;;
*)
	cat /tmp/gate.log >&2
	fail "no health answer: '$answer'"
	;;
esac
rm -rf /tmp/gate /tmp/gate.log /tmp/key /tmp/example.gguf /tmp/settings.json

expect /opt/gigaam/cuda.py 644
expect /opt/gigaam/server.py 644
expect /opt/gigaam/ffmpeg 755
for f in CCCL-LICENSE.txt transcribe.cpp-MIT.txt ggml-MIT.txt GigaAM-MIT.txt; do
	[ -s "/licenses/$f" ] || fail "licence text /licenses/$f is missing"
done

# The start program gives whisper-server a flag that came with 1.9.6-r3; no
# engine is started here, so look for its name in the program.
grep -qa -- '--max-decoded-bytes' /opt/whisper/whisper-server ||
	fail "whisper-server does not know --max-decoded-bytes: older than 1.9.6-r3"

bash /smoke/smoke-gigaam.sh

echo "smoke: all passed"
