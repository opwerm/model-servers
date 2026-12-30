#!/bin/sh
# The gate's tests: the start program, and llama-swap with a stand-in engine in
# place of the two real ones. No GPU and no model.
#
# llama-swap is built by the same stage of the Dockerfile as the image's, from
# the same commit with the same Go, for the machine that runs the test. That
# needs Docker; LLAMA_SWAP=<binary> skips it.
set -eu

here=$(cd "$(dirname "$0")" && pwd)

if [ -z "${LLAMA_SWAP:-}" ]; then
	work=$(mktemp -d)
	trap 'rm -rf "$work"' EXIT
	docker buildx build --progress plain -f "$here/../Dockerfile" --target llama-swap-binary \
		--output "type=local,dest=$work" "$here/../.."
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
