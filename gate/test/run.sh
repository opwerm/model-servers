#!/bin/sh
# The gate's tests: the start program, and llama-swap with a stand-in engine in
# place of the two real ones. No GPU and no model.
#
# llama-swap is the release the image holds, for the machine that runs the test.
set -eu

here=$(cd "$(dirname "$0")" && pwd)
version=$(sed -n 's/^ARG LLAMA_SWAP_VERSION=//p' "$here/../Dockerfile")

case $(uname -m) in
x86_64)
	arch=amd64
	sum=925c5e968328aecf528eaf6a418e928119f6e821b709b328f953d1896dc325ac
	;;
aarch64)
	arch=arm64
	sum=$(sed -n 's/^ARG LLAMA_SWAP_SHA256=//p' "$here/../Dockerfile")
	;;
*)
	echo "no llama-swap for $(uname -m)" >&2
	exit 1
	;;
esac

if [ -z "${LLAMA_SWAP:-}" ]; then
	work=$(mktemp -d)
	trap 'rm -rf "$work"' EXIT
	curl -fsSL --retry 5 -o "$work/llama-swap.tar.gz" \
		"https://github.com/mostlygeek/llama-swap/releases/download/v$version/llama-swap_${version}_linux_$arch.tar.gz"
	echo "$sum  $work/llama-swap.tar.gz" | sha256sum -c -
	tar -xzf "$work/llama-swap.tar.gz" -C "$work" llama-swap
	LLAMA_SWAP=$work/llama-swap
fi
export LLAMA_SWAP

cd "$here/../start"
test -z "$(gofmt -l . ../test)"
go vet ./...
go test -count=1 ./...
cd "$here"
go vet ./...
go test -count=1 -v -timeout 15m ./...
