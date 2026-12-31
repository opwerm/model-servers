#!/bin/bash
# check-libs.sh <image root> <file>...: every library that the files need, and
# that those libraries need, is found in the image. libcuda.so.1 is the one
# exception. Only readelf: nothing is run or loaded.
set -euo pipefail

root=$1
shift
# ARCH: the image's, if it is not this machine's. LIBDIRS: more directories of
# the image to look in, with spaces between.
read -ra more <<<"${LIBDIRS:-}"
dirs=(/opt/cuda/lib "/usr/lib/${ARCH:-$(uname -m)}-linux-gnu" /usr/lib "${more[@]}")

declare -A seen=()
queue=("$@")
bad=0
while [ ${#queue[@]} -gt 0 ]; do
	file=${queue[0]}
	queue=("${queue[@]:1}")
	# A file that is missing or is no ELF file stops the check here.
	needed=$(readelf -d "$root$file")
	needed=$(sed -n 's/.*(NEEDED).*\[\(.*\)\]$/\1/p' <<<"$needed")
	for lib in $needed; do
		[ -z "${seen[$lib]:-}" ] || continue
		seen[$lib]=1
		if [ "$lib" = libcuda.so.1 ]; then
			echo "$lib: from the node's driver"
			continue
		fi
		found=
		for d in "${dirs[@]}"; do
			if [ -e "$root$d/$lib" ]; then
				found=$d/$lib
				break
			fi
		done
		if [ -z "$found" ]; then
			echo "MISSING: $lib, needed by $file" >&2
			bad=1
			continue
		fi
		echo "$lib: $found"
		queue+=("$found")
	done
done
exit "$bad"
