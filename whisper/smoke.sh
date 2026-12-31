#!/bin/bash
# The checks that need the image's own user. It runs inside the `smoke` stage of
# the Dockerfile, with one second of tone per format in /smoke/audio. It does
# not start whisper-server and loads none of NVIDIA's libraries.
set -euo pipefail

fail() { echo "smoke: FAIL: $*" >&2; exit 1; }

[ "$(id -u):$(id -g)" = 65532:65532 ] || fail "runs as $(id -u):$(id -g), not 65532:65532"

# Set in the image, so that freed memory of long files is not kept per thread.
[ "${MALLOC_ARENA_MAX:-}" = 2 ] || fail "MALLOC_ARENA_MAX is '${MALLOC_ARENA_MAX:-}', not 2"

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

# The decoder has one protocol, no reader of lists and no video decoder.
protocols=$(ffmpeg -hide_banner -protocols | tr -d ' ' | grep -cvE '^(Supportedfileprotocols:|Input:|Output:|file|)$' || true)
[ "$protocols" = 0 ] || fail "the decoder has more protocols than file"
lists=$(ffmpeg -hide_banner -demuxers | awk '$1 ~ /^D/ { print $2 }' | grep -E '^(concat|hls|dash|imf|sdp|applehttp|image2)$' || true)
[ -z "$lists" ] || fail "the decoder reads lists: $lists"
video=$(ffmpeg -hide_banner -decoders | awk '$1 ~ /^V[A-Z.]{5}$/ && $2 != "=" { print $2 }')
[ -z "$video" ] || fail "the decoder reads pictures: $video"

# The command whisper-server itself runs on an upload (--convert), with the
# reader it forces. One second at 16 kHz, 16 bit, mono is 32000 bytes of sound.
decode() {
	local reader extra=() filter=()
	case $1 in
	*.ogg) reader=ogg ;;
	*.flac) reader=flac ;;
	*.mp3) reader=mp3 ;;
	*.wav) reader=wav ;;
	*) reader=mov extra=(-xerror -enable_drefs 0) filter=(-af "aresample=16000,asetpts=N/SR/TB") ;;
	esac
	rm -f /tmp/smoke.wav
	ffmpeg -nostdin -v error -timelimit 1800 -max_alloc 268435456 -protocol_whitelist file -f "$reader" "${extra[@]}" \
		-i "$1" -map 0:a:0 -vn "${filter[@]}" -y -ar 16000 -ac 1 -c:a pcm_s16le /tmp/smoke.wav
}
count=0
for audio in /smoke/audio/good/*; do
	decode "$audio" || fail "ffmpeg cannot read $audio"
	[ "$(head -c 4 /tmp/smoke.wav)" = RIFF ] || fail "$audio: no WAV header"
	[ "$(stat -c %s /tmp/smoke.wav)" -ge 30000 ] || fail "$audio: WAV too short"
	count=$((count + 1))
done
[ "$count" -eq 10 ] || fail "$count good files, not 10"
# An MP4 without sound, cut short or with damaged sound is refused.
for audio in /smoke/audio/damaged/*.mp4; do
	! decode "$audio" 2>/dev/null || fail "ffmpeg took $audio"
done
rm -f /tmp/smoke.wav

echo "smoke: all passed"
