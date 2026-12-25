# The same scripts as CI. A build needs a buildx builder with a native arm64
# node: the CUDA compile is long and needs up to 3.9 GB.

jobs := env_var_or_default("JOBS", "4")

default:
    @just --list

# Needs Docker, no builder.
lint:
    sh scripts/lint.sh

# The image, the release gate and the tests without a GPU. Nothing is kept.
smoke:
    docker buildx build --platform linux/arm64 -f whisper/Dockerfile --target smoke \
        --build-arg JOBS={{jobs}} --output type=cacheonly --progress plain .
