#!/bin/bash
# release-gate.sh <image root> <reference dir>: may this image be published?
# It only reads files. It fails when
#   - a licence text is missing,
#   - one of the three NVIDIA libraries differs from the one in NVIDIA's package,
#   - any other file of NVIDIA's packages is in the image, under any name, or a
#     file is there that is named like a library of NVIDIA's (libcuda.so.1 too).
# The reference dir is made from the packages (whisper/Dockerfile, `toolchain`):
#   shipped.sha256  "<sum>  <name>" of the three libraries
#   all.sha256      "<sum> <path>" of every file of every package
set -euo pipefail

root=$(cd "$1" && pwd)
ref=$2
bad=0
problem() {
	echo "release-gate: $*" >&2
	bad=1
}

# The licence texts of an image with whisper-server; another image names its own
# in LICENCE_TEXTS, with spaces between.
texts=${LICENCE_TEXTS:-NVIDIA.md NVIDIA-CUDA-EULA.txt README.md model-servers-MIT.txt whisper.cpp-MIT.txt
	whisper-server-third-party.txt Whisper-model-OpenAI-MIT.txt Silero-VAD-MIT.txt
	FFmpeg-LGPL-2.1.txt FFmpeg-LICENSE.md}
for f in $texts; do
	[ -s "$root/licenses/$f" ] || problem "licence text /licenses/$f is missing"
done

[ "$(wc -l <"$ref/shipped.sha256")" -eq 3 ] || problem "the reference does not name three libraries"
[ -s "$ref/all.sha256" ] || problem "the reference list of NVIDIA's files is empty"

allowed=" "
while read -r sum name; do
	file=opt/cuda/lib/$name
	allowed+="$file "
	if [ ! -f "$root/$file" ] || [ -L "$root/$file" ]; then
		problem "/$file is missing or a link"
		continue
	fi
	got=$(sha256sum "$root/$file" | cut -d' ' -f1)
	[ "$got" = "$sum" ] || problem "/$file differs from the file in NVIDIA's package"
done <"$ref/shipped.sha256"

# By name: libraries and tools of NVIDIA's, and anything else in /opt/cuda.
while IFS= read -r path; do
	rel=${path#"$root"/}
	case "$allowed" in *" $rel "*) continue ;; esac
	problem "/$rel must not be in the image"
done < <(find "$root" \( -type f -o -type l \) \( \
	-path "$root/opt/cuda/*" -o -path "$root/usr/local/cuda*" -o -name 'libcuda*' \
	-o -name 'libcublas*' -o -name 'libcufft*' -o -name 'libcufile*' -o -name 'libcurand*' \
	-o -name 'libcusolver*' -o -name 'libcusparse*' -o -name 'libcupti*' -o -name 'libnv*' \
	-o -name 'nvcc*' \))

# By content: a renamed file of any package. The licence files are meant to be
# there; files under 4 KiB are not in the list.
declare -A nvidia=()
while read -r sum path; do nvidia[$sum]=$path; done <"$ref/all.sha256"
while IFS= read -r path; do
	rel=${path#"$root"/}
	case "$allowed" in *" $rel "*) continue ;; esac
	case "$rel" in licenses/*) continue ;; esac
	sum=$(sha256sum "$path" | cut -d' ' -f1)
	[ -z "${nvidia[$sum]:-}" ] || problem "/$rel is NVIDIA's ${nvidia[$sum]}"
done < <(find "$root" -xdev -type f -size +4k ! -path "$root/proc/*" ! -path "$root/sys/*" ! -path "$root/dev/*" ! -path "$root/models/*")

[ "$bad" -eq 0 ] && echo "release-gate: passed"
exit "$bad"
