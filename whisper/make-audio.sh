#!/bin/bash
# make-audio.sh DIR: the files of the checks, so that no recording is kept in
# the repository. DIR/good holds a second of sound in each container the server
# takes; DIR/damaged what it has to refuse with 400; DIR/unknown with 415.
set -euo pipefail
out=$1
mkdir -p "$out/good" "$out/damaged" "$out/unknown"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
ff() { ffmpeg -nostdin -hide_banner -v error -y "$@"; }
tone() { ff -f lavfi -i sine=frequency=440:duration=1 -ac 1 "$@"; }
# A small square picture and sound, as a phone's round video message is.
video=(-f lavfi -i testsrc=size=384x384:rate=30:duration=1)
h264=(-c:v libx264 -pix_fmt yuv420p)

good=$out/good
tone -c:a libopus "$good/opus.ogg"
tone -c:a libvorbis "$good/vorbis.ogg"
tone -c:a flac "$good/tone.flac"
tone -c:a libmp3lame "$good/tone.mp3"
tone -c:a pcm_s16le "$good/tone.wav"
tone -c:a aac "$good/tone.m4a"
tone -c:a aac "$good/tone.mp4"
ff "${video[@]}" -f lavfi -i sine=frequency=440:duration=1 "${h264[@]}" -c:a aac -ac 1 -shortest "$good/round.mp4"
# An MP3 cut out of a longer one starts inside a frame.
ff -f lavfi -i sine=frequency=440:duration=3 -ac 1 -c:a libmp3lame -id3v2_version 0 -write_xing 0 "$tmp/long.mp3"
tail -c +101 "$tmp/long.mp3" >"$good/cut.mp3"
# A FLAC file with an ID3 tag in front.
{
	printf 'ID3\x04\x00\x00\x00\x00\x00\x0a'
	head -c 10 /dev/zero
	cat "$good/tone.flac"
} >"$good/tagged.flac"

damaged=$out/damaged
ff "${video[@]}" "${h264[@]}" "$damaged/nosound.mp4"
# The index in front, so that half of the file still looks like one.
ff -f lavfi -i sine=frequency=440:duration=5 -ac 1 -c:a aac -movflags +faststart "$tmp/fast.mp4"
size=$(stat -c %s "$tmp/fast.mp4")
head -c "$((size / 2))" "$tmp/fast.mp4" >"$damaged/half.mp4"
# The index is whole, the sound in the second half is not sound.
{
	head -c "$((size / 2))" "$tmp/fast.mp4"
	head -c "$((size - size / 2))" /dev/zero | tr '\0' '\377'
} >"$damaged/broken.mp4"
head -c 32 "$tmp/fast.mp4" >"$damaged/noindex.mp4"
printf 'RIFF\0\0\0\0WAVEgarbage' >"$damaged/garbage.wav"
printf 'OggSgarbage' >"$damaged/garbage.ogg"

unknown=$out/unknown
printf '#EXTM3U\n/etc/hostname\n' >"$unknown/list.m3u8"
printf "ffconcat version 1.0\nfile '/etc/hostname'\n" >"$unknown/list.ffconcat"
printf 'just some text, not a recording\n' >"$unknown/text.ogg"
tone -c:a libopus "$unknown/tone.webm"
tone -c:a aac -f adts "$unknown/tone.aac"
