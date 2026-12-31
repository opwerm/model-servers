# The same scripts as CI. A build needs a buildx builder with a native arm64
# node: the CUDA compile is long and needs up to 3.9 GB.

jobs := env_var_or_default("JOBS", "4")

default:
    @just --list

# Needs Docker, no builder.
lint:
    sh scripts/lint.sh

# Fetch, convert and check one model of models/models.json (docs/models.md).
model name:
    python3 -I scripts/models.py get {{quote(name)}}

# The same for every model of the list.
models:
    python3 -I scripts/models.py get --all

# whisper: the image, the release gate and the tests without a GPU. Nothing is kept.
smoke:
    docker buildx build --platform linux/arm64 -f whisper/Dockerfile --target smoke \
        --build-arg JOBS={{jobs}} --output type=cacheonly --progress plain .

# gate: the start program and llama-swap with a stand-in engine. No GPU, no
# model. Needs Go, and Docker to build llama-swap.
test-gate:
    sh gate/test/run.sh

# gate: the image, the release gate and its checks. Nothing is kept.
smoke-gate:
    docker buildx build --platform linux/arm64 -f gate/Dockerfile --target smoke \
        --build-arg JOBS={{jobs}} --output type=cacheonly --progress plain .

# gigaam: the image, its tests and the server on made speech, for this machine.
smoke-gigaam:
    docker buildx build -f gigaam/Dockerfile --target smoke --build-arg JOBS={{jobs}} --output type=cacheonly --progress plain .

# gigaam on CUDA: the image, the release gate and the tests without a GPU, on
# amd64 with QEMU for arm64.
smoke-gigaam-cuda:
    docker buildx build --platform linux/arm64 -f gigaam/Dockerfile.cuda --target smoke \
        --build-arg JOBS={{jobs}} --output type=cacheonly --progress plain .

# layout: the image, its tests and the server on a drawn page, for this machine.
smoke-layout:
    docker buildx build -f layout/Dockerfile --target smoke --output type=cacheonly --progress plain .
