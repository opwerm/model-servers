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

# An MP4 with its index in front, so that half of it still looks like a file.
ff -i "$out/en.wav" -c:a aac -movflags +faststart "$out/fast.mp4"
ff -i "$out/ru.wav" -c:a libmp3lame "$out/ru.mp3"
# An MP3 with a tag and a cover picture.
ff -f lavfi -i color=red:s=64x64 -frames:v 1 "$tmp/cover.jpg"
ff -i "$out/en.wav" -i "$tmp/cover.jpg" -map 0:a -map 1:v -c:a libmp3lame -c:v copy -id3v2_version 3 \
	-metadata title=cover -disposition:v attached_pic "$out/cover.mp3"
# The start of a WebM whose times the test sets to zero.
ff -f lavfi -i anullsrc=r=48000:cl=mono -t 60 -c:a libopus -b:a 6k -frame_duration 60 "$out/quiet.webm"

# Speech without a single pause: 72 sentences joined by "and then". This order
# of them holds several windows for which the model alone gives no text.
subjects=("the teacher" "my neighbour" "a young doctor" "the old farmer" "our driver" "the manager" "his sister" "the student")
verbs=("said that" "believes that" "forgot that" "noticed that" "heard that" "hopes that")
objects=("the train will arrive late in the evening" "we should paint the kitchen next week"
	"the market opens before nine o clock" "the river was very high last spring"
	"nobody answered the telephone yesterday" "the new library has many good books"
	"the weather will change on friday" "they sold the house for a fair price")
text=""
# Each word of three digits: subject, verb, object.
for n in 455 033 011 533 641 303 622 611 247 210 013 214 513 253 620 532 221 520 \
	504 527 517 752 020 530 626 030 243 117 545 431 520 603 545 224 125 411 \
	254 710 146 015 436 200 723 252 602 622 034 232 735 724 732 132 722 134 \
	505 025 434 422 034 554 725 525 622 725 242 327 451 616 444 012 742 352; do
	text+="${text:+ and then }${subjects[${n:0:1}]} ${verbs[${n:1:1}]} ${objects[${n:2:1}]}"
done
echo "$text" >"$out/nopause.txt"
espeak-ng -v en-us -s 160 -w "$tmp/raw.wav" "$text"
ff -i "$tmp/raw.wav" -ac 1 -ar 16000 -c:a libopus -b:a 32k "$out/nopause.ogg"

# A long recording: the two sentences and pauses, again and again.
ff -f lavfi -i anullsrc=r=16000:cl=mono -t 3 -c:a pcm_s16le "$tmp/pause.wav"
printf "file '%s'\n" "$out/en.wav" "$tmp/pause.wav" "$out/ru.wav" "$tmp/pause.wav" >"$tmp/list"
ff -f concat -safe 0 -i "$tmp/list" -c copy "$tmp/round.wav"
ff -stream_loop -1 -i "$tmp/round.wav" -t "$long" -c:a libopus -b:a 24k "$out/long.ogg"
echo "$long" >"$out/long.seconds"
