#!/bin/bash
# The checks that need the image: its user and files, the tests, and the server
# on speech that was made while the image was built. It runs inside the `smoke`
# stage of the Dockerfile, without a network.
set -euo pipefail

fail() { echo "smoke: FAIL: $*" >&2; exit 1; }

[ "$(id -u):$(id -g)" = 65532:65532 ] || fail "runs as $(id -u):$(id -g), not 65532:65532"

# Directories that only root can list make find fail; they hold no programs.
special=$(find / -xdev -type f -perm /6000 2>/dev/null || true)
[ -z "$special" ] || fail "setuid or setgid: $special"

# mode and owner: nothing here can be changed by the user that runs it.
expect() {
	got=$(stat -c '%a %u:%g' "$1") || fail "$1 is missing"
	[ "$got" = "$2 0:0" ] || fail "$1 is $got, not $2 0:0"
}
expect /models 755
expect /models/model.gguf 444
expect /models/vad.bin 444
writable=$(find /opt /models /licenses /usr/local/bin -perm /022 ! -type l)
[ -z "$writable" ] || fail "writable by others: $writable"

echo "${MODEL_SHA256:?}  /models/model.gguf" | sha256sum --strict -c - || fail "the model is not the pinned one"
echo "${VAD_SHA256:?}  /models/vad.bin" | sha256sum --strict -c - || fail "the voice model is not the pinned one"

for name in README.md model-servers-MIT.txt transcribe.cpp-MIT.txt ggml-MIT.txt miniz-MIT.txt Silero-VAD-MIT.txt \
	GigaAM-MIT.txt tinyBLAS-MIT.txt yarn-MIT.txt Sleef-BSL-1.0.txt FFmpeg-LGPL-2.1.txt FFmpeg-LICENSE.md \
	Arm-optimized-routines-MIT.txt Unicode-3.0.txt; do
	[ -s "/licenses/$name" ] || fail "licence text /licenses/$name is missing"
done

# No GPU code.
gpu=$(find /opt -name '*vulkan*' -o -name '*cuda*' -o -name '*opencl*')
[ -z "$gpu" ] || fail "GPU backend in the image: $gpu"

# The decoder has one protocol and no reader of lists.
ffmpeg=/usr/local/bin/ffmpeg
[ "$($ffmpeg -hide_banner -protocols | tr -d ' ' | grep -cvE '^(Supportedfileprotocols:|Input:|Output:|file|)$')" = 0 ] ||
	fail "the decoder has more protocols than file"
lists=$($ffmpeg -hide_banner -demuxers | awk '$1 ~ /^D/ { print $2 }' | grep -E '^(concat|hls|dash|imf|sdp|applehttp|image2)$' || true)
[ -z "$lists" ] || fail "the decoder reads lists: $lists"

PYTHONPATH=/opt/transcribe/site:/opt/gigaam python3 /smoke/test.py || fail "tests"
python3 /smoke/smoke.py /opt/gigaam/server.py /smoke/audio || fail "server"

echo "smoke: all passed"
