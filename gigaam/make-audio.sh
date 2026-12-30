#!/bin/bash
# make-audio.sh DIR LONG_SECONDS: the recordings of the smoke test. The speech
# is made by espeak-ng from the sentences below, so no recording is kept in the
# repository.
set -euo pipefail
out=$1 long=$2
mkdir -p "$out"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
ff() { ffmpeg -nostdin -hide_banner -v error -y "$@"; }

say() { # say <file> <voice> <text>
	espeak-ng -v "$2" -s 140 -w "$tmp/raw.wav" "$3"
	ff -i "$tmp/raw.wav" -ac 1 -ar 16000 -c:a pcm_s16le "$1"
}
say "$out/en.wav" en-us "The weather is very good today. We will walk to the river after breakfast."
say "$out/ru.wav" ru "Сегодня очень хорошая погода. После завтрака мы пойдём на реку."

for f in "ogg -c:a libopus" "mp3 -c:a libmp3lame" "flac -c:a flac" "mp4 -c:a aac" "webm -c:a libopus"; do
	read -r ext flags <<<"$f"
	# shellcheck disable=SC2086 # $flags is split into words on purpose
	ff -i "$out/en.wav" $flags "$out/en.$ext"
done

ff -f lavfi -i anullsrc=r=16000:cl=mono -t 20 -c:a pcm_s16le "$out/silence.wav"

# A long recording: the two sentences and pauses, again and again.
ff -f lavfi -i anullsrc=r=16000:cl=mono -t 3 -c:a pcm_s16le "$tmp/pause.wav"
printf "file '%s'\n" "$out/en.wav" "$tmp/pause.wav" "$out/ru.wav" "$tmp/pause.wav" >"$tmp/list"
ff -f concat -safe 0 -i "$tmp/list" -c copy "$tmp/round.wav"
ff -stream_loop -1 -i "$tmp/round.wav" -t "$long" -c:a libopus -b:a 24k "$out/long.ogg"
echo "$long" >"$out/long.seconds"
