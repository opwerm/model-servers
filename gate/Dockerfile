# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
#
# The gate: llama-swap in front of llama-server and whisper-server, with CUDA
# 13.2 for a Jetson Orin with JetPack 7.2. arm64 only. The build context is the
# root of the repository.
#
# Targets:
#   image    the gate without any model (the default, the last stage)
#   smoke    the same plus the checks; the build fails if one fails
#   source   the sources of the LGPL parts, for a release
#   llama-swap-binary   llama-swap alone, for this machine: the tests use it
#
# whisper-server, ffmpeg and NVIDIA's three libraries are taken from this
# repository's released whisper-server image, by digest: the same bytes, not a
# second build of them. llama-server and llama-swap are built here.
#
# The image holds files of NVIDIA that are not open source: see
# gate/LICENSES/NVIDIA.md. Nothing of NVIDIA's runs on the build machine except
# the compile tools, and no NVIDIA file is stripped or patched.

# Build and runtime use the same Debian as whisper/Dockerfile: the programs
# taken from its image are linked against this C library.
ARG BASE_IMAGE=docker.io/library/debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979
ARG GO_IMAGE=docker.io/library/golang:1.27-trixie@sha256:9e90ede802d84ae4c908cea5ebd9751386bd5c925d94e51c45b38844341e4e50
ARG WHISPER_IMAGE=ghcr.io/opwerm/whisper-server:v1.9.6-r2@sha256:430f23ae90b44c03a060edbc730507c30ad12dc9678ef3501970f9695126b8df

# The same values as whisper/Dockerfile (scripts/lint.sh compares them). The
# packages and their SHA-256 are in whisper/cuda/packages.sha256.
ARG CUDA_REPO=https://developer.download.nvidia.com/compute/cuda/repos/debian13/sbsa
ARG CUDA_KEY_FILE=8793F200.pub
ARG CUDA_SIGNER_FPR=02182E60104FCDC26EAE1B8597A5D4CB8793F200

# Compile jobs. 4 jobs need several GB of memory.
ARG JOBS=4

# The FFmpeg whose binary the whisper image holds, for the `source` target.
ARG FFMPEG_VERSION=8.1.4
ARG FFMPEG_SHA256=8155bdaf6640bfcec206d543a152832d1737a225eb64edf7d9e4f912f0f04bac

# renovate: datasource=github-releases depName=mostlygeek/llama-swap extractVersion=^v(?<version>.+)$
ARG LLAMA_SWAP_VERSION=287
# llama-swap: the commit is what is built, the one of the tag v<version>. Change
# it with the version.
ARG LLAMA_SWAP_COMMIT=8f0cfefbec8079f751b6944e49711524e13ed78c

# The licence of the code from github.com/kelindar/event (v1.5.2) that is inside
# llama-swap, in internal/event: llama-swap's tree does not carry the text.
ARG EVENT_LICENSE_URL=https://raw.githubusercontent.com/kelindar/event/a21322c4ad486f377823561cc6d85574c5ca7d57/LICENSE
ARG EVENT_LICENSE_SHA256=7c6bda7c63c1bb1eb778d1e7cf0f208071b99e878f463d32e589c9f6eab1fb72

# llama.cpp: the commit is what is built; the build number names it.
ARG LLAMA_CPP_BUILD=13681
ARG LLAMA_CPP_COMMIT=1d113fe07aaf9ab8cd2348b386df10c6df711374

# llama.cpp includes nvml.h, which whisper's toolchain does not have. Only this
# header is taken from the package: llama-server looks for the library itself
# when it starts, and works without it.
ARG NVML_DEB=cuda-nvml-dev-13-2_13.2.82-1_arm64.deb
ARG NVML_SHA256=e68870d7ad38b35fccdc2bf9970f17c56361f203286535cec65ed3313a1243ad

FROM ${BASE_IMAGE} AS fetch
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
RUN apt-get -o Acquire::Retries=5 update \
 && apt-get -o Acquire::Retries=5 install -y --no-install-recommends ca-certificates curl xz-utils \
 && rm -rf /var/lib/apt/lists/*

FROM fetch AS ffmpeg-source
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
ARG FFMPEG_VERSION
ARG FFMPEG_SHA256
RUN curl -fsSL --retry 8 --retry-all-errors --retry-delay 15 --connect-timeout 30 \
      -o /ffmpeg.tar.xz "https://ffmpeg.org/releases/ffmpeg-${FFMPEG_VERSION}.tar.xz" \
 && echo "${FFMPEG_SHA256}  /ffmpeg.tar.xz" | sha256sum -c -

# The same stage as whisper/Dockerfile's, line for line (scripts/lint.sh
# compares them), so that both share its cache.
FROM fetch AS toolchain
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
ARG CUDA_REPO
ARG CUDA_KEY_FILE
ARG CUDA_SIGNER_FPR
COPY whisper/cuda/packages.sha256 /cuda/packages.sha256
WORKDIR /cuda
# Besides the toolkit, this records what NVIDIA's packages hold, for the
# release gate: /nvidia-ref/all.sha256 (every file) and the three libraries
# that may be in the image, and copies the packages' own licence files.
# The cd is in a subshell, for `cp --parents`; only libcublas-13-2's copy of
# the EULA goes into the image.
# hadolint ignore=DL3003
RUN apt-get -o Acquire::Retries=5 update \
 && apt-get -o Acquire::Retries=5 install -y --no-install-recommends build-essential cmake git gnupg ninja-build pkg-config \
 && curl -fsSL --retry 8 --retry-all-errors --retry-delay 15 --connect-timeout 30 \
      -o /cuda/key.asc "${CUDA_REPO}/${CUDA_KEY_FILE}" \
 && got="$(gpg --homedir "$(mktemp -d)" --show-keys --with-colons /cuda/key.asc | awk -F: '$1 == "fpr" { print $10 }')" \
 && test "$got" = "${CUDA_SIGNER_FPR}" \
 && echo "deb [signed-by=/cuda/key.asc] ${CUDA_REPO} /" >/etc/apt/sources.list.d/cuda.list \
 && apt-get -o Acquire::Retries=5 update \
 && awk '{ print $2 }' packages.sha256 | sed -E 's/^([^_]+)_([^_]+)_.*$/\1=\2/' \
      | xargs apt-get -o Acquire::Retries=5 download \
 && sha256sum --strict -c packages.sha256 \
 && mkdir -p /nvidia-ref/licences /tmp/x \
 && for deb in *.deb; do \
      name="${deb%%_*}"; \
      mkdir "/tmp/x/$name"; \
      dpkg-deb -x "$deb" "/tmp/x/$name"; \
    done \
 && find /tmp/x -type f -size +4k -exec sha256sum {} + | sed 's| /tmp/x/| |' >/nvidia-ref/all.sha256 \
 && for lib in libcudart libcublas libcublasLt; do \
      found="$(find /tmp/x -type f -name "${lib}.so.*")"; \
      test "$(wc -w <<<"$found")" = 1; \
      echo "$(sha256sum "$found" | cut -d' ' -f1)  ${lib}.so.13"; \
    done >/nvidia-ref/shipped.sha256 \
 && (cd /tmp/x && find . -type f \( -iname 'EULA*' -o -iname 'LICENSE*' -o -name copyright \) -exec cp --parents {} /nvidia-ref/licences/ \;) \
 && rm -rf /tmp/x /etc/apt/sources.list.d/cuda.list \
 && apt-get -o Acquire::Retries=5 install -y --no-install-recommends ./*.deb \
 && rm -rf /cuda/*.deb /var/lib/apt/lists/*
# The stub of libcuda (cuda-driver-dev) is for the linker only.
ENV PATH=/usr/local/cuda/bin:$PATH \
    LIBRARY_PATH=/usr/local/cuda/lib64/stubs

FROM fetch AS llama-source
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
ARG LLAMA_CPP_COMMIT
RUN apt-get -o Acquire::Retries=5 update \
 && apt-get -o Acquire::Retries=5 install -y --no-install-recommends git \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /src
RUN git init -q . \
 && for try in 1 2 3 4 5 6; do \
      git fetch -q --depth 1 https://github.com/ggml-org/llama.cpp "${LLAMA_CPP_COMMIT}" && break; \
      sleep $((try * 15)); \
    done \
 && git checkout -q FETCH_HEAD \
 && test "$(git rev-parse HEAD)" = "${LLAMA_CPP_COMMIT}"

# The same architecture flags as whisper's build: see whisper/Dockerfile.
# llama.cpp has its own ggml, linked statically into llama-server, and
# whisper-server has whisper.cpp's inside it: the two cannot mix.
# No web UI, no TLS, no download of one, and no starting of other programs.
FROM toolchain AS llama
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
ARG JOBS
ARG LLAMA_CPP_BUILD
ARG LLAMA_CPP_COMMIT
ARG CUDA_REPO
ARG NVML_DEB
ARG NVML_SHA256
RUN curl -fsSL --retry 8 --retry-all-errors --retry-delay 15 --connect-timeout 30 -o /tmp/nvml.deb "${CUDA_REPO}/${NVML_DEB}" \
 && echo "${NVML_SHA256}  /tmp/nvml.deb" | sha256sum -c - \
 && dpkg-deb -x /tmp/nvml.deb /tmp/nvml \
 && mkdir -p /opt/nvml \
 && find /tmp/nvml -type f -name nvml.h -exec cp {} /opt/nvml/ \; \
 && test -s /opt/nvml/nvml.h \
 && rm -rf /tmp/nvml /tmp/nvml.deb
COPY --from=llama-source /src /src
WORKDIR /src
RUN cmake -S . -B build -G Ninja \
      -DCMAKE_BUILD_TYPE=Release \
      -DBUILD_SHARED_LIBS=OFF \
      -DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=87-real \
      -DCMAKE_CUDA_RUNTIME_LIBRARY=Shared -DCMAKE_CUDA_FLAGS=-I/opt/nvml \
      -DGGML_NATIVE=OFF -DGGML_CPU_ARM_ARCH=armv8.2-a+dotprod+fp16 \
      -DGGML_OPENMP=OFF \
      -DLLAMA_BUILD_COMMON=ON -DLLAMA_BUILD_TOOLS=ON -DLLAMA_BUILD_SERVER=ON \
      -DLLAMA_BUILD_APP=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF \
      -DLLAMA_BUILD_UI=OFF -DLLAMA_USE_PREBUILT_UI=OFF -DLLAMA_OPENSSL=OFF \
      -DLLAMA_SUBPROCESS=OFF \
      -DLLAMA_BUILD_NUMBER="${LLAMA_CPP_BUILD}" -DLLAMA_BUILD_COMMIT="${LLAMA_CPP_COMMIT:0:7}" \
      -DCMAKE_EXE_LINKER_FLAGS="-static-libgcc -static-libstdc++" \
 && cmake --build build --target llama-server -j"${JOBS}" \
 && ldd build/bin/llama-server
# The licence texts, from the sources that were compiled.
RUN mkdir /out \
 && cp LICENSE /out/llama.cpp-MIT.txt \
 && { for f in vendor/cpp-httplib/LICENSE licenses/LICENSE-jsonhpp vendor/wuffs/LICENSE \
          vendor/hash/xxhash/LICENSE vendor/hash/sha256/LICENSE vendor/hash/rotate-bits/LICENSE.md; do \
        printf '\n===== %s =====\n\n' "$f"; cat "$f"; \
      done; \
      printf '\n===== vendor/hash/sha1/sha1.c =====\n\n'; sed -n '1,/\*\//p' vendor/hash/sha1/sha1.c; \
      printf '\n===== vendor/sheredom/subprocess.h =====\n\n'; sed -n '/unencumbered/,/unlicense\.org/p' vendor/sheredom/subprocess.h; \
      printf '\n===== vendor/miniaudio/miniaudio.h =====\n\n'; sed -n '/^This software is available as a choice/,$p' vendor/miniaudio/miniaudio.h; \
    } >/out/llama-server-third-party.txt

# The start program, cross compiled: Go needs no emulation.
FROM --platform=$BUILDPLATFORM ${GO_IMAGE} AS gate-start
WORKDIR /src
COPY gate/start/go.mod gate/start/*.go ./
RUN CGO_ENABLED=0 GOOS=linux GOARCH=arm64 GOTOOLCHAIN=local \
    go build -trimpath -buildvcs=false -ldflags="-s -w" -o /out/gate-start . \
 && cp /usr/local/go/LICENSE /out/Go-BSD-3-Clause.txt

# llama-swap, built from the pinned commit, and the licence texts of the Go
# modules that the binary itself says it holds. A module without a licence file
# stops the build. Built without the tags of its release builds, `embed_ui` and
# `embed_src`: no web page (and so none of its JavaScript) and no copy of the
# source inside. Cross compiled, for the platform that is asked for.
FROM --platform=$BUILDPLATFORM ${GO_IMAGE} AS llama-swap
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
ARG TARGETARCH
ARG LLAMA_SWAP_VERSION
ARG LLAMA_SWAP_COMMIT
ARG EVENT_LICENSE_URL
ARG EVENT_LICENSE_SHA256
WORKDIR /src
RUN git init -q . \
 && for try in 1 2 3 4 5 6; do \
      git fetch -q --depth 1 https://github.com/mostlygeek/llama-swap "${LLAMA_SWAP_COMMIT}" && break; \
      sleep $((try * 15)); \
    done \
 && git checkout -q FETCH_HEAD \
 && test "$(git rev-parse HEAD)" = "${LLAMA_SWAP_COMMIT}"
RUN CGO_ENABLED=0 GOOS=linux GOARCH="${TARGETARCH}" GOTOOLCHAIN=local \
    go build -mod=readonly -trimpath -buildvcs=false \
      -ldflags="-s -w -X main.version=v${LLAMA_SWAP_VERSION} -X main.commit=${LLAMA_SWAP_COMMIT:0:7}" \
      -o /out/llama-swap . \
 && cp LICENSE.md /out/llama-swap-MIT.txt \
 && curl -fsSL --retry 8 --retry-all-errors --retry-delay 15 --connect-timeout 30 \
      -o /tmp/event-LICENSE "${EVENT_LICENSE_URL}" \
 && echo "${EVENT_LICENSE_SHA256}  /tmp/event-LICENSE" | sha256sum -c -
RUN go version -m /out/llama-swap \
      | awk '$1 == "dep" { if (p != "") print p, v; p = $2; v = $3 } $1 == "=>" { p = $2; v = $3 } END { print p, v }' >modules \
 && test "$(wc -l <modules)" -gt 20 \
 && while read -r path version; do \
      dir="$(go mod download -json "$path@$version" | sed -n 's/^\t"Dir": "\(.*\)",$/\1/p')"; \
      test -n "$dir"; \
      files="$(find "$dir" -maxdepth 1 -type f \( -iname 'LICEN[CS]E*' -o -iname 'COPYING*' -o -iname 'NOTICE*' \) ! -name '*.go' | sort)"; \
      test -n "$files" || { echo "no licence file: $path $version" >&2; exit 1; }; \
      for f in $files; do \
        printf '\n===== %s %s: %s =====\n\n' "$path" "$version" "${f##*/}"; cat "$f"; \
      done; \
    done <modules >/out/llama-swap-third-party.txt \
 && { printf '\n===== github.com/kelindar/event, in internal/event: LICENSE =====\n\n'; cat /tmp/event-LICENSE; } \
      >>/out/llama-swap-third-party.txt

FROM scratch AS llama-swap-binary
COPY --from=llama-swap /out/llama-swap /llama-swap

# Always the arm64 image, whatever builds it: its files are only copied.
# hadolint ignore=DL3029
FROM --platform=linux/arm64 ${WHISPER_IMAGE} AS whisper-release

FROM ${BASE_IMAGE} AS final
COPY --from=llama-swap      /out/llama-swap                /usr/local/bin/llama-swap
COPY --from=gate-start      /out/gate-start                /usr/local/bin/gate-start
# Each engine in a directory of its own.
COPY --from=llama           /src/build/bin/llama-server    /opt/llama/llama-server
COPY --from=whisper-release /usr/local/bin/whisper-server  /opt/whisper/whisper-server
# whisper-server calls `ffmpeg` by name.
COPY --from=whisper-release /usr/local/bin/ffmpeg          /usr/local/bin/ffmpeg
COPY --from=whisper-release /opt/cuda/lib/                 /opt/cuda/lib/
# The whisper image's licence texts, then this image's own: its README.md and
# NVIDIA.md replace theirs.
COPY --from=whisper-release /licenses/                     /licenses/
COPY gate/LICENSES/                                        /licenses/
COPY --from=llama           /out/                          /licenses/
COPY --from=gate-start      /out/Go-BSD-3-Clause.txt       /licenses/
COPY --from=llama-swap      /out/llama-swap-MIT.txt /out/llama-swap-third-party.txt /licenses/
COPY LICENSE                                               /licenses/model-servers-MIT.txt
# libcuda.so.1 is not here: the node's driver brings it. The nvidia runtime
# injects nothing unless NVIDIA_VISIBLE_DEVICES is set.
ENV LD_LIBRARY_PATH=/opt/cuda/lib \
    NVIDIA_VISIBLE_DEVICES=all
USER 65532:65532
WORKDIR /tmp
EXPOSE 8080
ENTRYPOINT ["/usr/local/bin/gate-start"]

# ---- checks; none of this is in the image ----

# The release gate (scripts/release-gate.sh) and the library check. Both only
# read the files of the image. The gate compares NVIDIA's libraries from the
# whisper image with the packages that llama-server was built against.
FROM toolchain AS release-gate
COPY --from=final / /image/
COPY scripts/check-libs.sh scripts/release-gate.sh /checks/
RUN bash /checks/release-gate.sh /image /nvidia-ref \
 && bash /checks/check-libs.sh /image \
      /usr/local/bin/llama-swap /usr/local/bin/gate-start /usr/local/bin/ffmpeg \
      /opt/llama/llama-server /opt/whisper/whisper-server \
      /opt/cuda/lib/libcudart.so.13 /opt/cuda/lib/libcublas.so.13 /opt/cuda/lib/libcublasLt.so.13 \
 && touch /passed

# No engine is started here and NVIDIA's libraries are not loaded: the CUDA EULA
# is for systems with NVIDIA GPUs.
FROM final AS smoke
COPY --from=release-gate /passed /smoke/gate-passed
COPY gate/smoke.sh /smoke/smoke.sh
# Runs as the image's user, which the script checks.
RUN --network=none ["/bin/bash", "/smoke/smoke.sh"]

# The sources of the LGPL parts, with the build recipe.
FROM fetch AS source-fetch
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
RUN sed -i 's/^Types: deb$/Types: deb deb-src/' /etc/apt/sources.list.d/debian.sources \
 && apt-get -o Acquire::Retries=5 update \
 && apt-get -o Acquire::Retries=5 install -y --no-install-recommends dpkg-dev \
 && mkdir -p /source/glibc
WORKDIR /source/glibc
RUN apt-get -o Acquire::Retries=5 source --download-only "glibc=$(dpkg-query -W -f='${source:Version}' libc6)"

FROM scratch AS source
COPY --from=source-fetch /source/ /
COPY --from=ffmpeg-source /ffmpeg.tar.xz /ffmpeg/
COPY LICENSE .dockerignore /recipe/
COPY scripts/ /recipe/scripts/
COPY whisper/ /recipe/whisper/
COPY gate/ /recipe/gate/

FROM final AS image
ARG RELEASE=dev
ARG REVISION=unknown
LABEL org.opencontainers.image.title="model-gate" \
      org.opencontainers.image.source="https://github.com/opwerm/model-servers" \
      org.opencontainers.image.version="$RELEASE" \
      org.opencontainers.image.revision="$REVISION" \
      org.opencontainers.image.licenses="MIT AND LGPL-2.1-or-later AND LicenseRef-NVIDIA-CUDA-EULA" \
      org.opencontainers.image.description="llama-swap with llama-server and whisper-server, with CUDA for a Jetson Orin. The NVIDIA files in /opt/cuda/lib are not MIT: see /licenses/NVIDIA.md"
