# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
#
# The converter of BAAI/bge-reranker-v2-m3 to GGUF Q8_0: llama.cpp's
# convert_hf_to_gguf.py, which writes Q8_0 itself. The build context is this
# directory. scripts/models.py runs the result without network.
#
# The bytes of the output are pinned in models/models.json: after a change here,
# convert again and compare. amd64 only, so that the arithmetic is the same.

ARG BASE_IMAGE=docker.io/library/python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

# The commit of the llama.cpp tag b13712.
ARG LLAMA_CPP_COMMIT=0376b39f91ade6d482b3a863771cb18114c6fa9e

FROM ${BASE_IMAGE} AS source
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
ARG LLAMA_CPP_COMMIT
RUN apt-get -o Acquire::Retries=5 update \
 && apt-get -o Acquire::Retries=5 install -y --no-install-recommends ca-certificates git \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /src
RUN git init -q . \
 && for try in 1 2 3 4 5 6; do \
      git fetch -q --depth 1 https://github.com/ggml-org/llama.cpp "${LLAMA_CPP_COMMIT}" && break; \
      sleep $((try * 15)); \
    done \
 && git checkout -q FETCH_HEAD \
 && test "$(git rev-parse HEAD)" = "${LLAMA_CPP_COMMIT}" \
 && rm -rf .git

FROM ${BASE_IMAGE}
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
COPY requirements.txt /requirements.txt
# torch's CPU build is not on PyPI. Every wheel is checked against its hash.
RUN python3 -m pip install --no-cache-dir --require-hashes --no-deps --only-binary=:all: \
      --extra-index-url https://download.pytorch.org/whl/cpu -r /requirements.txt
COPY --from=source /src/convert_hf_to_gguf.py /llama.cpp/
COPY --from=source /src/conversion/           /llama.cpp/conversion/
COPY --from=source /src/gguf-py/              /llama.cpp/gguf-py/
COPY --from=source /src/LICENSE               /llama.cpp/
ENV HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    OMP_NUM_THREADS=2
USER 65532:65532
ENTRYPOINT ["nice", "-n", "15", "python3", "/llama.cpp/convert_hf_to_gguf.py"]
