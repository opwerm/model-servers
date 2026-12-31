#!/bin/sh
# gigaam/Dockerfile.cuda repeats pins and the decoder of gigaam/Dockerfile.
# They must stay the same.
set -eu
cd "$(dirname "$0")/.."

# The options of FFmpeg's configure that say what is in it.
decoder() { sed -n '/^ && \.\/configure/,/--enable-filter/p' "$1" | grep -oE -- '--(disable|enable)-[^ ]+' |
	grep -v -- '--enable-cross-compile' | sort; }

bad=0
for arg in BASE_IMAGE MODEL_REV MODEL_SHA256 VAD_REV VAD_SHA256 FFMPEG_VERSION FFMPEG_SHA256 \
	TRANSCRIBE_VERSION TRANSCRIBE_COMMIT; do
	a=$(grep "^ARG $arg=" gigaam/Dockerfile || true)
	b=$(grep "^ARG $arg=" gigaam/Dockerfile.cuda || true)
	[ -n "$a" ] && [ "$a" = "$b" ] || { echo "gigaam copies: ARG $arg differs" >&2; bad=1; }
done
a=$(decoder gigaam/Dockerfile)
b=$(decoder gigaam/Dockerfile.cuda)
[ -n "$a" ] && [ "$a" = "$b" ] || { echo "gigaam copies: the decoder differs" >&2; bad=1; }
[ "$bad" = 0 ] && echo "gigaam copies: passed"
exit "$bad"
