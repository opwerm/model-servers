#!/bin/sh
# The sources of every Debian package of an image, for its `source` target.
#
# Usage, in a stage of the image itself:
#   debian-sources.sh list <file>
#     writes one line "source=version" for each source package
# and then in a stage of the same Debian, as root:
#   debian-sources.sh fetch <list> <directory>
#     downloads the source package of each line into <directory>/<source>_<version>
#
# The sources come from the mirror, by apt, which checks them against Debian's
# signed index. A version that has left the mirror is taken from
# snapshot.debian.org. A version that neither has fails the build, with its
# name. Files from snapshot.debian.org are checked by hashes that come from it
# over https, not by a signature of Debian's.
set -eu

snapshot=${SNAPSHOT_URL:-https://snapshot.debian.org}

fail() { echo "debian-sources: $*" >&2; exit 1; }

list() { # list <file>
	# The source of each installed package, and the sources that Debian names in
	# Built-Using: their code is inside a package (the LGPL Rust libraries in
	# apt's sqv, for one), so their source belongs to it.
	# shellcheck disable=SC2016 # the fields are dpkg-query's, not the shell's
	dpkg-query -W -f='${source:Package}=${source:Version}\n${Built-Using}\n' >"$1.all"
	tr ',' '\n' <"$1.all" | sed -e 's/^ *//' -e 's/ *(= *\([^)]*\))$/=\1/' -e '/^$/d' |
		LC_ALL=C sort -u >"$1"
	rm "$1.all"
	[ -s "$1" ] || fail "no packages"
}

get() { # get <url> <file>
	curl -fsSL --proto '=https' --retry 8 --retry-delay 15 --retry-connrefused --connect-timeout 30 -o "$2" "$1"
}

# One source package from snapshot.debian.org, into the current directory.
from_snapshot() { # from_snapshot <source> <version>
	get "$snapshot/mr/package/$1/$(jq -rn --arg v "$2" '$v|@uri')/srcfiles?fileinfo=1" .files.json || return 1
	# Each file's address is its SHA-1; its name is the one in Debian's own archive.
	jq -r '.fileinfo | to_entries[] | .key as $hash
		| ([.value[] | select(.archive_name == "debian" or .archive_name == "debian-security")][0] // .value[0])
		| "\($hash) \(.name)"' .files.json >.files || return 1
	[ -s .files ] || return 1
	# Not "name": sh has one set of variables, and that one is fetch's.
	while read -r hash file; do
		case $file in
		*/* | .* | -*) fail "$1=$2: snapshot names a file '$file'" ;;
		esac
		get "$snapshot/file/$hash" "$file" || return 1
		echo "$hash  $file" | sha1sum -c --quiet - || return 1
	done <.files
	rm .files .files.json
	# The other files are the ones that the package's description names.
	sed -n '/^Checksums-Sha256:/,/^[^ C]/s/^ \([0-9a-f]\{64\}\) [0-9]* \(.*\)$/\1  \2/p' \
		"$1_${2#*:}.dsc" >.sha256 || return 1
	sha256sum -c --quiet .sha256 || return 1
	rm .sha256
}

fetch() { # fetch <list> <directory>
	packages=$(realpath "$1")
	mkdir -p "$2"
	out=$(realpath "$2")
	sed -i 's/^Types: deb$/Types: deb deb-src/' /etc/apt/sources.list.d/debian.sources
	# Without Error-Mode an index that fails to load is only a warning.
	apt-get -o Acquire::Retries=5 -o APT::Update::Error-Mode=any update
	apt-get -o Acquire::Retries=5 install -y --no-install-recommends ca-certificates curl dpkg-dev jq
	cp "$packages" "$out/packages.list"
	while IFS='=' read -r name version; do
		dir="$out/${name}_${version#*:}"
		mkdir "$dir"
		cd "$dir"
		# apt takes no other version than the named one.
		if ! apt-get -o Acquire::Retries=5 source --download-only --only-source "$name=$version"; then
			echo "debian-sources: $name=$version is not on the mirror, asking $snapshot"
			rm -rf "$dir"
			mkdir "$dir"
			cd "$dir"
			from_snapshot "$name" "$version" ||
				fail "no source of $name=$version, neither on the mirror nor on $snapshot"
		fi
		[ -s "${name}_${version#*:}.dsc" ] || fail "no source of $name=$version: no .dsc"
		cd "$out"
	done <"$packages"
	echo "debian-sources: $(wc -l <"$packages") source packages"
}

case ${1:-} in
list) list "$2" ;;
fetch) fetch "$2" "$3" ;;
*) fail "usage: debian-sources.sh list <file> | fetch <list> <directory>" ;;
esac
