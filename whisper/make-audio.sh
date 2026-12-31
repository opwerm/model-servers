#!/bin/bash
# make-audio.sh DIR: the files of the checks, so that no recording is kept in
# the repository. DIR/good holds a second of sound in each container the server
# takes; DIR/more other kinds of files it has to read; DIR/damaged what it has
# to refuse with 400; DIR/unknown with 415; DIR/limit files around a limit on
# the decoded sound.
set -euo pipefail
out=$1
mkdir -p "$out/good" "$out/more" "$out/damaged" "$out/unknown"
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

# Other kinds of files that have to be read. Junk is the same on every run.
more=$out/more
junk() { head -c "$1" < <(yes 'not sound'); }
zeros() { head -c "$1" /dev/zero; }
# An ID3 tag with ten bytes of padding.
id3() { printf 'ID3\x04\x00\x00\x00\x00\x00\x0a' && zeros 10; }
sec() { tone -c:a "$@"; }

# Ogg: the codecs, pictures, more than one stream, and parts that are not sound.
sec flac "$more/flac.ogg"
sec libspeex -ar 16000 "$more/speex.ogg"
sec libopus -ac 6 "$more/opus_6ch.ogg"
ff -f lavfi -i sine=frequency=440:duration=1 -f lavfi -i sine=frequency=800:duration=1 \
	-map 0 -map 1 -ac 1 -c:a libopus "$more/two_opus_streams.ogg"
small=(-f lavfi -i testsrc=size=128x128:rate=10:duration=1 -f lavfi -i sine=frequency=440:duration=1)
ff "${small[@]}" -c:v libtheora -c:a libvorbis -ac 1 "$more/theora_vorbis.ogg"
ff "${small[@]}" -c:v libtheora -c:a libopus -ac 1 "$more/theora_opus.ogg"
# Files put one after the other: the same codec, or another one.
ff -f lavfi -i sine=frequency=500:duration=1 -ac 2 -c:a libopus "$tmp/stereo.ogg"
ff -f lavfi -i sine=frequency=500:duration=1 -ac 2 -ar 22050 -c:a libvorbis "$tmp/rate.ogg"
cat "$good/opus.ogg" "$good/opus.ogg" >"$more/chain_opus_opus.ogg"
cat "$good/opus.ogg" "$tmp/stereo.ogg" >"$more/chain_opus_stereo.ogg"
cat "$good/opus.ogg" "$good/vorbis.ogg" >"$more/chain_opus_vorbis.ogg"
cat "$good/vorbis.ogg" "$good/vorbis.ogg" >"$more/chain_vorbis_vorbis.ogg"
cat "$good/vorbis.ogg" "$tmp/rate.ogg" >"$more/chain_vorbis_rate.ogg"
cat "$good/vorbis.ogg" "$good/opus.ogg" >"$more/chain_vorbis_opus.ogg"
# A cover picture as a comment, small and large.
picture() { # picture <png> <metadata file>
	be() { printf '%b' "$(printf '\\x%02x\\x%02x\\x%02x\\x%02x' $(($1 >> 24 & 255)) $(($1 >> 16 & 255)) $(($1 >> 8 & 255)) $(($1 & 255)))"; }
	{
		printf ';FFMETADATA1\nMETADATA_BLOCK_PICTURE='
		{
			be 3
			be 9
			printf 'image/png'
			be 0
			be 600
			be 600
			be 24
			be 0
			be "$(stat -c %s "$1")"
			cat "$1"
		} | base64 -w0 | sed 's/=/\\=/g'
		echo
	} >"$2"
}
ff -f lavfi -i testsrc=size=600x600:duration=0.04 -frames:v 1 "$tmp/small.png"
ff -f lavfi -i 'nullsrc=size=600x600,geq=random(1)*255:128:128' -frames:v 1 "$tmp/big.png"
for size in small big; do
	picture "$tmp/$size.png" "$tmp/$size.txt"
	for codec in opus vorbis flac; do
		encoder=lib$codec
		[ "$codec" != flac ] || encoder=flac
		ff -f lavfi -i sine=frequency=440:duration=1 -i "$tmp/$size.txt" -map 0 -map_metadata 1 -ac 1 \
			-c:a "$encoder" "$more/${codec}_${size}_picture.ogg"
	done
done
ff -f lavfi -i sine=frequency=440:duration=20 -ac 1 -c:a libopus "$tmp/long.ogg"
size=$(stat -c %s "$tmp/long.ogg")
head -c "$((size / 2))" "$tmp/long.ogg" >"$more/cut_end.ogg"
{ cat "$tmp/long.ogg" && junk 5000; } >"$more/trailing_junk.ogg"
{
	head -c "$((size / 3))" "$tmp/long.ogg"
	junk 3000
	tail -c "+$((size / 3 + 3000))" "$tmp/long.ogg"
} >"$more/hole.ogg"

# An ID3 tag, or zeros, in front.
{ id3 && cat "$good/opus.ogg"; } >"$more/tagged.ogg"
{ id3 && id3 && cat "$good/opus.ogg"; } >"$more/tagged_twice.ogg"
{ zeros 100 && cat "$good/opus.ogg"; } >"$more/zeros.ogg"

# MP3: zeros or junk in front, a picture, joined, cut at the end, MPEG 2.5.
sec libmp3lame -id3v2_version 0 -write_xing 0 "$tmp/raw.mp3"
for count in 4 3000 9000 20000 500000; do
	{ zeros "$count" && cat "$tmp/raw.mp3"; } >"$more/zeros_$count.mp3"
done
for count in 700 20000; do
	{ junk "$count" && cat "$tmp/raw.mp3"; } >"$more/junk_$count.mp3"
done
{ printf '\xff\xff\xff\xff' && tail -c +5 "$tmp/raw.mp3"; } >"$more/broken_header.mp3"
head -c "$(($(stat -c %s "$good/tone.mp3") / 2))" "$good/tone.mp3" >"$more/cut_end.mp3"
cat "$good/tone.mp3" "$good/tone.mp3" >"$more/joined.mp3"
sec libmp3lame -ar 8000 "$more/mpeg25.mp3"
for size in small big; do
	ff -f lavfi -i sine=frequency=440:duration=1 -i "$tmp/$size.png" -map 0 -map 1 -c:a libmp3lame -ac 1 \
		-c:v copy -id3v2_version 3 -disposition:v attached_pic "$more/${size}_picture.mp3"
done
sec mp2 -f mp2 "$more/tone.mp2"

# WAV with other kinds of sound.
for codec in pcm_mulaw pcm_alaw adpcm_ima_wav adpcm_ms pcm_f64le pcm_u8 pcm_s24le pcm_s32le pcm_f32le libmp3lame mp2; do
	sec "$codec" "$more/$codec.wav"
done

# MP4 and MOV.
sec aac -movflags +frag_keyframe+empty_moov+default_base_moof "$more/fragments.m4a"
ff -f lavfi -i sine=frequency=440:duration=1 -i "$tmp/small.png" -map 0 -map 1 -c:a aac -ac 1 \
	-c:v copy -disposition:v attached_pic "$more/cover.m4a"
# An MP4 with AAC that its sender calls Ogg or MP3, by name and by the type
# that goes with the name: it is read by its bytes.
cp "$good/tone.m4a" "$more/m4a_named.ogg"
cp "$good/tone.m4a" "$more/m4a_named.mp3"
# The times jump: forwards, and backwards.
sec aac -bsf:a "setts=ts='if(gt(N,20),TS+480000,TS)'" "$more/gap.m4a"
ff -f lavfi -i sine=frequency=440:duration=3 -ac 1 -c:a aac -bsf:a "setts=ts='if(gt(N,50),TS-20000,TS)'" "$more/backwards.m4a"
{ cat "$good/tone.m4a" && junk 2000; } >"$more/trailing_junk.m4a"
sec libopus -f mp4 "$more/opus.mp4"
sec libmp3lame -f mp4 "$more/mp3.mp4"
sec flac -strict -2 -f mp4 "$more/flac.mp4"
sec pcm_s16le -f mov "$more/pcm.mov"
ff -f lavfi -i testsrc=size=64x64:rate=10:duration=1 -f lavfi -i sine=frequency=440:duration=2 \
	"${h264[@]}" -c:a aac -ac 1 "$more/video_shorter.mp4"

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
# The same of an MP4 in fragments.
ff -f lavfi -i sine=frequency=440:duration=3 -ac 1 -c:a aac -movflags +frag_keyframe+empty_moov+default_base_moof \
	"$tmp/fragments.mp4"
head -c "$(($(stat -c %s "$tmp/fragments.mp4") / 2))" "$tmp/fragments.mp4" >"$damaged/half_fragments.mp4"
printf 'RIFF\0\0\0\0WAVEgarbage' >"$damaged/garbage.wav"
printf 'OggSgarbage' >"$damaged/garbage.ogg"
# Cut inside the headers, and a video without sound.
head -c 200 "$tmp/long.ogg" >"$damaged/cut_in_headers.ogg"
ff -f lavfi -i testsrc=size=128x128:rate=10:duration=1 -c:v libtheora "$damaged/video_only.ogg"
# An MP4 that says one of its tables has 2147483647 entries. The count is after
# the version and flags, in `stsz` after the common size as well.
for table in stts:4 stsc:4 stsz:8; do
	name=${table%:*}
	at=$(grep -abo "$name" "$good/tone.m4a" | head -n 1 | cut -d: -f1)
	cp "$good/tone.m4a" "$damaged/huge_$name.m4a"
	printf '\x7f\xff\xff\xff' |
		dd of="$damaged/huge_$name.m4a" bs=1 seek="$((at + 4 + ${table#*:}))" conv=notrunc status=none
done

# For a server whose limit on the decoded sound is 1 MiB, 32.7 s of it: a
# second below, a second above, and a small file that grows when it is decoded
# (200 samples at one a second).
limit=$out/limit
mkdir -p "$limit"
long() { ff -f lavfi -i "sine=frequency=440:sample_rate=16000:duration=$1" -ac 1 "${@:2}"; }
long 32 -c:a pcm_s16le "$limit/under.wav"
long 33 -c:a pcm_s16le "$limit/over.wav"
long 40 -c:a aac "$limit/over.m4a"
zeros 400 >"$tmp/slow.raw"
ff -f s16le -ar 1 -ac 1 -i "$tmp/slow.raw" -c:a pcm_s16le "$limit/grows.wav"

unknown=$out/unknown
printf '#EXTM3U\n/etc/hostname\n' >"$unknown/list.m3u8"
printf "ffconcat version 1.0\nfile '/etc/hostname'\n" >"$unknown/list.ffconcat"
printf 'just some text, not a recording\n' >"$unknown/text.ogg"
tone -c:a libopus "$unknown/tone.webm"
tone -c:a aac -f adts "$unknown/tone.aac"
cp "$unknown/tone.aac" "$unknown/aac.mp3"
cp "$unknown/tone.webm" "$unknown/webm.ogg"
# A codec that the decoder does not have, and an Ogg without its start.
tone -c:a alac "$unknown/alac.m4a"
tail -c +5001 "$tmp/long.ogg" >"$unknown/cut_start.ogg"
# A WAV behind an ID3 tag, which ffmpeg cannot read.
{ id3 && cat "$good/tone.wav"; } >"$unknown/tagged.wav"
# FLAC cut at the start.
ff -f lavfi -i sine=frequency=440:duration=10 -ac 1 -c:a flac "$tmp/long.flac"
tail -c +3001 "$tmp/long.flac" >"$unknown/cut_start.flac"
