#!/bin/bash
# requests-test.sh <whisper-server> <tiny model> <audio dir>: uploads.patch and
# the image's decoder, on a build without CUDA. <audio dir> is from
# make-audio.sh, and `ffmpeg` on the PATH is the image's. It runs in the
# `no-gpu-test` stage of the Dockerfile; nothing of NVIDIA's is there.
set -euo pipefail

server=$1
model=$2
audio=$3
port=${PORT:-8080}
url=http://127.0.0.1:$port
work=$(mktemp -d)
pid=
trap '[ -z "$pid" ] || kill "$pid" 2>/dev/null || true; rm -rf "$work"' EXIT

fail() {
	cat "$work/log" >&2 || true
	echo "requests-test: FAIL: $*" >&2
	exit 1
}

start() { # start <temporary directory> [more flags]
	"$server" --host 127.0.0.1 --port "$port" --inference-path /v1/audio/transcriptions \
		--model "$model" --no-gpu --convert --tmp-dir "$1" "${@:2}" >"$work/log" 2>&1 &
	pid=$!
	curl -fsS -o /dev/null --retry 30 --retry-delay 1 --retry-connrefused "$url/health" || fail "it did not start"
}

stop() {
	kill "$pid"
	wait "$pid" 2>/dev/null || true
	pid=
}

post() { # post <file>: prints the status, the answer goes to $work/answer
	curl -sS -o "$work/answer" -w '%{http_code}' -F "file=@$1" -F response_format=json \
		"$url/v1/audio/transcriptions"
}

empty() { # empty <when>: nothing but what was there before the server
	left=$(ls -A "$work/tmp")
	[ "$left" = "$(printf 'keep.txt\nwhisper-server-notes.wav')" ] || fail "$1, in the temporary directory: $left"
}

expect() { # expect <status> <body or nothing> <file>...
	local status=$1 body=$2 file got
	shift 2
	for file; do
		got=$(post "$file")
		[ "$got" = "$status" ] || fail "${file##*/}: status $got, not $status: $(head -c 300 "$work/answer")"
		[ -z "$body" ] || [ "$(cat "$work/answer")" = "$body" ] || fail "${file##*/}: answer $(cat "$work/answer")"
		empty "after ${file##*/}"
		echo "ok: ${file##*/}: $got"
	done
}

# What a killed server left is removed at the start; other files stay.
mkdir "$work/tmp"
touch "$work/tmp/keep.txt" "$work/tmp/whisper-server-notes.wav" \
	"$work/tmp/whisper-server-20260101-000000-1.wav" "$work/tmp/whisper-server-20260101-000000-1.wav_temp.wav"
start "$work/tmp"
empty "after the start"
echo "ok: left-over files are removed at the start"

expect 200 "" "$audio"/good/* "$audio"/more/*
# A recording whose times go back is read whole, not up to there.
got=$(curl -sS -F "file=@$audio/more/backwards.m4a" -F response_format=verbose_json "$url/v1/audio/transcriptions" |
	grep -o '"duration":[0-9]*\.[0-9]' | head -n 1)
[ "$got" = '"duration":3.0' ] || fail "backwards.m4a: $got, not three seconds"
echo "ok: backwards.m4a: $got"
expect 400 '{"error":"the audio cannot be decoded"}' "$audio"/damaged/*
expect 415 '{"error":"unsupported audio format"}' "$audio"/unknown/*
# The other answers of the server are not turned into "File Not Found".
[ "$(curl -sS -o "$work/answer" -w '%{http_code}' -F x=y "$url/v1/audio/transcriptions")" = 400 ] ||
	fail "no file: not 400"
grep -q "no 'file' field" "$work/answer" || fail "no file: answer $(cat "$work/answer")"
[ "$(curl -sS -o /dev/null -w '%{http_code}' "$url/nothing")" = 404 ] || fail "unknown path: not 404"

# An upload that breaks off half way.
exec 3<>"/dev/tcp/127.0.0.1/$port"
printf 'POST /v1/audio/transcriptions HTTP/1.1\r\nHost: x\r\nContent-Type: multipart/form-data; boundary=b\r\nContent-Length: 100000\r\n\r\n--b\r\nContent-Disposition: form-data; name="file"; filename="a.ogg"\r\n\r\nOggS' >&3
exec 3>&-
sleep 1
expect 200 "" "$audio/good/opus.ogg"
# A form field that is not a number.
got=$(curl -sS -o "$work/answer" -w '%{http_code}' -F "file=@$audio/good/opus.ogg" -F temperature=warm \
	"$url/v1/audio/transcriptions")
[ "$got" = 400 ] || fail "temperature=warm: status $got, not 400"
grep -q 'should be a number' "$work/answer" || fail "temperature=warm: answer $(cat "$work/answer")"
echo "ok: a form field that is not a number is 400"
stop

# The decoded sound has a limit: 413 above it, never a part.
over='{"error":"the decoded audio is over the size limit of this server"}'
start "$work/tmp" --max-decoded-bytes $((1024 * 1024))
expect 200 "" "$audio/limit/under.wav"
expect 413 "$over" "$audio/limit/over.wav" "$audio/limit/over.m4a" "$audio/limit/grows.wav"
stop
# A decoded file of exactly the limit is read; one byte more is not.
for file in "$audio/good/opus.ogg" "$audio/good/tone.m4a"; do
	ffmpeg -nostdin -v error -y -i "$file" -map 0:a:0 -vn -ar 16000 -ac 1 -c:a pcm_s16le "$work/size.wav"
	size=$(wc -c <"$work/size.wav")
	start "$work/tmp" --max-decoded-bytes "$size"
	expect 200 "" "$file"
	stop
	start "$work/tmp" --max-decoded-bytes $((size - 1))
	expect 413 "$over" "$file"
	stop
done

# A decoder that ends with a fault of the server (EACCES, ENOENT, EMFILE) gives
# 500 for an MP4 too; one that ends with a fault of the file (EINVAL), 400.
mkdir "$work/bin"
# shellcheck disable=SC2016 # $1 and $(cat ...) are for the script
printf '#!/bin/sh\n[ "$1" = -version ] && exit 0\nexit "$(cat %s)"\n' "$work/code" >"$work/bin/ffmpeg"
chmod +x "$work/bin/ffmpeg"
PATH=$work/bin:$PATH start "$work/tmp"
for code in 243:500 254:500 232:500 234:400; do
	echo "${code%:*}" >"$work/code"
	got=$(post "$audio/good/tone.m4a")
	[ "$got" = "${code#*:}" ] || fail "decoder ends with ${code%:*}: status $got, not ${code#*:}"
	empty "after the decoder ended with ${code%:*}"
	echo "ok: decoder ends with ${code%:*}: $got"
done
stop

# A fault of the server stays 500: the temporary directory cannot be written.
start "$work/missing"
got=$(post "$audio/good/opus.ogg")
[ "$got" = 500 ] || fail "no temporary directory: status $got, not 500"
! grep -q -e "$work" "$work/answer" || fail "the answer has a path"
echo "ok: a fault of the server is 500"
stop

echo "requests-test: all passed"
