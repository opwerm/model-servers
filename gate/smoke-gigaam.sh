#!/bin/bash
# The gate with a gigaam model where there is no graphics chip: called by
# smoke.sh. A request must get an error soon, /health of the gate must go on
# answering, and with "log_engines" the log must say why. gigaam-server does not
# load here (no libcuda.so.1), so no code of NVIDIA's runs.
set -euo pipefail

fail() {
	cat /tmp/gate.log >&2 || true
	echo "smoke: FAIL: $*" >&2
	exit 1
}

# request <method> <path> <content type> <body file>: the answer on stdout.
request() {
	exec 3<>/dev/tcp/127.0.0.1/8080
	printf '%s %s HTTP/1.0\r\nAuthorization: Bearer example\r\nContent-Type: %s\r\nContent-Length: %s\r\n\r\n' \
		"$1" "$2" "$3" "$(stat -c %s "$4")" >&3
	cat "$4" >&3
	timeout 120 cat <&3
	exec 3>&-
}

printf 'example' >/tmp/key
printf 'not a model' >/tmp/example.gguf
: >/tmp/empty
printf -- '--x\r\nContent-Disposition: form-data; name="model"\r\n\r\nrussian\r\n--x\r\nContent-Disposition: form-data; name="file"; filename="a"\r\n\r\nnot a recording\r\n--x--\r\n' >/tmp/form

for log_engines in false true; do
	cat >/tmp/settings.json <<EOF
{
  "listen": "127.0.0.1:8080",
  "usable_mib": 100,
  "log_engines": $log_engines,
  "api_key_file": "/tmp/key",
  "models": [{"name": "russian", "engine": "gigaam", "args": ["--model", "/tmp/example.gguf"],
              "memory_mib": 100, "memory_source": "example"}],
  "sets": [["russian"]]
}
EOF
	gate-start -settings /tmp/settings.json >/tmp/gate.log 2>&1 &
	gate=$!
	for _ in $(seq 300); do
		if (exec 3<>/dev/tcp/127.0.0.1/8080) 2>/dev/null; then break; fi
		sleep 0.1
	done
	# Twice: the second request tries again, and is answered too.
	for try in 1 2; do
		started=$SECONDS
		answer=$(request POST /v1/audio/transcriptions 'multipart/form-data; boundary=x' /tmp/form) ||
			fail "request $try: no answer in 120 s"
		status=${answer%%$'\r'*}
		echo "smoke: log_engines=$log_engines, request $try: ${status} after $((SECONDS - started)) s: ${answer##*$'\r\n\r\n'}"
		case $status in
		*" 500 "*) ;;
		*) fail "request $try: not 500" ;;
		esac
	done
	case $(request GET /health text/plain /tmp/empty) in
	*" 200 "*) ;;
	*) fail "no health answer after a failed load" ;;
	esac
	kill "$gate"
	wait "$gate" || true
	echo "smoke: the gate's log with log_engines=$log_engines:"
	grep -v '"\(GET\|POST\) ' /tmp/gate.log || true
	if [ "$log_engines" = true ]; then
		grep -qF "cannot run on CUDA, and does not run on the processor instead" /tmp/gate.log ||
			fail "the log does not say why"
	fi
done
rm -rf /tmp/gate /tmp/gate.log /tmp/key /tmp/example.gguf /tmp/empty /tmp/form /tmp/settings.json
echo "smoke: gigaam through the gate, without a graphics chip: passed"
