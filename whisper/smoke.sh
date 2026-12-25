#!/bin/bash
# The checks that need the image's own user. It runs inside the `smoke` stage of
# the Dockerfile, with one second of tone per format in /smoke/audio. It does
# not start whisper-server and loads none of NVIDIA's libraries.
set -euo pipefail

fail() { echo "smoke: FAIL: $*" >&2; exit 1; }

[ "$(id -u):$(id -g)" = 65532:65532 ] || fail "runs as $(id -u):$(id -g), not 65532:65532"

special=$(find /usr/local/bin /opt/cuda /models /licenses -perm /6000)
[ -z "$special" ] || fail "setuid or setgid: $special"

# mode and owner: nothing here can be changed by the user that runs it.
expect() {
	got=$(stat -c '%a %u:%g' "$1") || fail "$1 is missing"
	[ "$got" = "$2 0:0" ] || fail "$1 is $got, not $2 0:0"
}
expect /usr/local/bin/whisper-server 755
expect /usr/local/bin/ffmpeg 755
expect /models 755
expect /models/model.bin 444
expect /models/vad.bin 444
writable=$(find /opt/cuda -type f -perm /022)
[ -z "$writable" ] || fail "writable by others: $writable"

sha256sum --strict -c - <<EOF || fail "a model is not the pinned one"
${MODEL_SHA256:?}  /models/model.bin
${VAD_SHA256:?}  /models/vad.bin
EOF

# The command whisper-server itself runs on an upload (--convert). One second at
# 16 kHz, 16 bit, mono is 32000 bytes of sound.
count=0
for audio in /smoke/audio/*; do
	ffmpeg -nostdin -v error -i "$audio" -y -ar 16000 -ac 1 -c:a pcm_s16le /tmp/smoke.wav ||
		fail "ffmpeg cannot read $audio"
	[ "$(head -c 4 /tmp/smoke.wav)" = RIFF ] || fail "$audio: no WAV header"
	[ "$(stat -c %s /tmp/smoke.wav)" -ge 30000 ] || fail "$audio: WAV too short"
	rm /tmp/smoke.wav
	count=$((count + 1))
done
[ "$count" -eq 5 ] || fail "$count test files, not 5"

echo "smoke: all passed"
