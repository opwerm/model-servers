# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
#
# whisper-server (whisper.cpp) with CUDA 13.2 for a Jetson Orin with JetPack
# 7.2. arm64 only. The build context is the root of the repository.
#
# Targets:
#   image    the server with its model (the default, the last stage)
#   smoke    the same plus the checks; the build fails if one fails
#   no-gpu-test  both patches and the decoder, on a build without CUDA; part of
#            smoke, and runs on any machine
#   source   the sources of the image's Debian packages and of FFmpeg, and the
#            recipe, for a release
#
# The image holds files of NVIDIA that are not open source: see
# whisper/LICENSES/NVIDIA.md. Nothing of NVIDIA's runs on the build machine
# except the compile tools, and no NVIDIA file is stripped or patched.

# Build and runtime use the same Debian, so the C library is the same.
ARG BASE_IMAGE=docker.io/library/debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979

# NVIDIA's apt repository for Debian 13 on arm64 (sbsa) and the fingerprint of
# the key that signs it. The packages and their SHA-256 are in
# whisper/cuda/packages.sha256. CUDA 13.2.1 is what JetPack 7.2 ships.
ARG CUDA_REPO=https://developer.download.nvidia.com/compute/cuda/repos/debian13/sbsa
ARG CUDA_KEY_FILE=8793F200.pub
ARG CUDA_SIGNER_FPR=02182E60104FCDC26EAE1B8597A5D4CB8793F200

# The licences of NVIDIA's CCCL (Thrust, CUB, libcu++): open source, and code of
# its headers is compiled into whisper-server, so they go into the image. The
# text is the LICENSE of CCCL's release of the headers' version
# (cuda-cccl 13.2.75 holds 3.2).
ARG CCCL_LICENSE_URL=https://raw.githubusercontent.com/NVIDIA/cccl/v3.2.0/LICENSE
ARG CCCL_LICENSE_SHA256=f96f51edda77fb9897de29d924d615e6bd153f4969db85fc6b7a22d7a624631e

# Compile jobs. 4 jobs need up to 3.9 GB of memory.
ARG JOBS=4

# The models' pins, checked at download and again by the smoke test.
ARG VAD_SHA256=2aa269b785eeb53a82983a20501ddf7c1d9c48e33ab63a41391ac6c9f7fb6987
ARG MODEL_SHA256=394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2

# The decoder's source.
# renovate: datasource=github-tags depName=FFmpeg/FFmpeg extractVersion=^n(?<version>.+)$
ARG FFMPEG_VERSION=8.1.4
# Signature checked by hand against key FCF986EA15E6E293A5644F10B4322F04D67658D8.
ARG FFMPEG_SHA256=8155bdaf6640bfcec206d543a152832d1737a225eb64edf7d9e4f912f0f04bac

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

FROM fetch AS cccl-licence
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
ARG CCCL_LICENSE_URL
ARG CCCL_LICENSE_SHA256
RUN curl -fsSL --retry 8 --retry-all-errors --retry-delay 15 --connect-timeout 30 \
      -o /CCCL-LICENSE.txt "${CCCL_LICENSE_URL}" \
 && echo "${CCCL_LICENSE_SHA256}  /CCCL-LICENSE.txt" | sha256sum -c -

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

# The compiler without NVIDIA's packages, for what needs no CUDA.
FROM fetch AS tools
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
RUN apt-get -o Acquire::Retries=5 update \
 && apt-get -o Acquire::Retries=5 install -y --no-install-recommends build-essential cmake ninja-build \
 && rm -rf /var/lib/apt/lists/*

# A decoder for untrusted audio files, so it is built with almost nothing in it:
# no network, no playlists, no video decoder, no external libraries, one
# protocol (file), and only the formats of speech. MP4/M4A for its AAC sound
# only. whisper-server (--convert) forces the reader by the file's first bytes
# (uploads.patch). It is linked against Debian's glibc dynamically.
FROM tools AS ffmpeg
ARG JOBS
COPY --from=ffmpeg-source /ffmpeg.tar.xz /src/ffmpeg.tar.xz
WORKDIR /src
RUN tar -xJf ffmpeg.tar.xz --strip-components=1 \
 && ./configure \
      --disable-everything --disable-autodetect --disable-network \
      --disable-doc --disable-debug --disable-ffplay --disable-ffprobe \
      --disable-avdevice --disable-swscale --disable-x86asm \
      --enable-protocol=file \
      --enable-demuxer=ogg,flac,mp3,wav,mov \
      --enable-parser=opus,vorbis,mpegaudio,flac,aac \
      --enable-decoder=opus,vorbis,speex,mp2float,mp3float,flac,aac,pcm_u8,pcm_s16le,pcm_s24le,pcm_s32le,pcm_f32le,pcm_f64le,pcm_mulaw,pcm_alaw,adpcm_ima_wav,adpcm_ms \
      --enable-encoder=pcm_s16le --enable-muxer=wav \
      --enable-filter=aresample,aformat,anull,asetpts \
 && make -j"${JOBS}" ffmpeg \
 && strip ffmpeg && ./ffmpeg -hide_banner -version

# whisper.cpp at the pinned commit, with our two patches.
FROM fetch AS whisper-source
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
# The commit, not the tag, is what is checked out. Change both together; a
# release tag must be whisper/v<WHISPER_VERSION>-r<n>.
# renovate: datasource=github-tags depName=ggml-org/whisper.cpp extractVersion=^v(?<version>.+)$
ARG WHISPER_VERSION=1.9.6
ARG WHISPER_COMMIT=96ec4d9823e9d0211944172da35f9f29134af990
RUN apt-get -o Acquire::Retries=5 update \
 && apt-get -o Acquire::Retries=5 install -y --no-install-recommends git \
 && rm -rf /var/lib/apt/lists/*
COPY whisper/require-gpu.patch whisper/uploads.patch /
WORKDIR /src
RUN git init -q . \
 && for try in 1 2 3 4 5 6; do \
      git fetch -q --depth 1 https://github.com/ggml-org/whisper.cpp "${WHISPER_COMMIT}" && break; \
      sleep $((try * 15)); \
    done \
 && git checkout -q FETCH_HEAD \
 && test "$(git rev-parse HEAD)" = "${WHISPER_COMMIT}"
# git apply has no fuzz; a hunk that had to be moved fails the build too.
RUN git apply --verbose /require-gpu.patch /uploads.patch 2>&1 | tee /tmp/apply.log \
 && ! grep -q "offset" /tmp/apply.log \
 && git diff --stat

# The files of the checks, made by Debian's ffmpeg (make-audio.sh): one second
# of tone in each format the decoder takes, and files it has to refuse. None of
# this is in the image.
FROM ${BASE_IMAGE} AS smoke-audio
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
RUN apt-get -o Acquire::Retries=5 update \
 && apt-get -o Acquire::Retries=5 install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/*
COPY whisper/make-audio.sh /make-audio.sh
RUN bash /make-audio.sh /audio

# The patches and the decoder, tried on the same sources built without CUDA, for
# the processor of the build machine: there is no GPU, so the server must not
# start unless --no-gpu is given; then requests-test.sh sends it files. None of
# this is in the image; `smoke` needs it to pass.
FROM tools AS no-gpu-test
ARG JOBS
COPY --from=whisper-source /src /src
COPY --from=ffmpeg /src/ffmpeg /usr/local/bin/ffmpeg
COPY --from=smoke-audio /audio/ /audio/
COPY whisper/no-gpu-test.sh whisper/requests-test.sh /
WORKDIR /src
RUN cmake -S . -B build -G Ninja \
      -DCMAKE_BUILD_TYPE=Release \
      -DBUILD_SHARED_LIBS=OFF \
      -DGGML_CUDA=OFF -DGGML_NATIVE=OFF -DGGML_OPENMP=OFF \
      -DWHISPER_BUILD_TESTS=OFF \
 && cmake --build build --target whisper-server -j"${JOBS}"
RUN --network=none bash /no-gpu-test.sh /src/build/bin/whisper-server /src/models/for-tests-ggml-tiny.bin \
 && bash /requests-test.sh /src/build/bin/whisper-server /src/models/for-tests-ggml-tiny.bin /audio \
 && touch /passed

FROM toolchain AS whisper
ARG JOBS
COPY --from=whisper-source /src /src
WORKDIR /src
# 87 is the Orin's compute capability (8.7). `-real` leaves the PTX out.
# NATIVE is off, so the build does not depend on the machine that runs it.
# The CUDA runtime is linked as the shared library, and the program is not
# stripped: NVIDIA's code is only in NVIDIA's own files, unchanged.
# ggml-cuda links libcuda.so.1 itself (GGML_CUDA_NO_VMM is off), so without the
# node's driver the server should not start at all. Read from the CMake files,
# not run.
RUN cmake -S . -B build -G Ninja \
      -DCMAKE_BUILD_TYPE=Release \
      -DBUILD_SHARED_LIBS=OFF \
      -DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=87-real \
      -DCMAKE_CUDA_RUNTIME_LIBRARY=Shared \
      -DGGML_NATIVE=OFF -DGGML_CPU_ARM_ARCH=armv8.2-a+dotprod+fp16 \
      -DGGML_OPENMP=OFF \
      -DWHISPER_BUILD_TESTS=OFF \
      -DCMAKE_EXE_LINKER_FLAGS="-static-libgcc -static-libstdc++" \
 && cmake --build build --target whisper-server -j"${JOBS}" \
 && ldd build/bin/whisper-server
RUN mkdir -p /out/lib \
 && cp -L /usr/local/cuda/lib64/libcudart.so.13 /usr/local/cuda/lib64/libcublas.so.13 \
          /usr/local/cuda/lib64/libcublasLt.so.13 /out/lib/ \
 && ls -l /out/lib

# Voice activity detection: without it Whisper invents words in silence.
FROM fetch AS vad-model
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
ARG VAD_REV=9ffd54a1e1ee413ddf265af9913beaf518d1639b
ARG VAD_SHA256
RUN mkdir -m 0755 /models \
 && curl -fsSL --retry 8 --retry-all-errors --retry-delay 15 --connect-timeout 30 \
      -o /models/vad.bin "https://huggingface.co/ggml-org/whisper-vad/resolve/${VAD_REV}/ggml-silero-v6.2.0.bin" \
 && echo "${VAD_SHA256}  /models/vad.bin" | sha256sum -c - \
 && chmod 0444 /models/vad.bin

FROM fetch AS model
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
ARG MODEL_REV=5359861c739e955e79d9a303bcbc70fb988958b1
ARG MODEL=ggml-large-v3-turbo-q5_0.bin
ARG MODEL_SHA256
RUN mkdir -m 0755 /models \
 && curl -fsSL --retry 8 --retry-all-errors --retry-delay 15 --connect-timeout 30 \
      -o /models/model.bin "https://huggingface.co/ggerganov/whisper.cpp/resolve/${MODEL_REV}/${MODEL}" \
 && echo "${MODEL_SHA256}  /models/model.bin" | sha256sum -c - \
 && chmod 0444 /models/model.bin

FROM ${BASE_IMAGE} AS runtime
COPY --from=ffmpeg    /src/ffmpeg                     /usr/local/bin/ffmpeg
COPY --from=whisper   /src/build/bin/whisper-server   /usr/local/bin/whisper-server
COPY --from=whisper   /out/lib/                       /opt/cuda/lib/
# The whole directory: COPY --chmod=0444 of one file makes /models unreadable.
COPY --from=vad-model /models/                        /models/
# The licences of everything above. Debian's own stay in /usr/share/doc.
COPY whisper/LICENSES/                                /licenses/
COPY LICENSE                                          /licenses/model-servers-MIT.txt
# NVIDIA's EULA as their package carries it (its `copyright` file).
COPY --from=toolchain /nvidia-ref/licences/libcublas-13-2/usr/share/doc/libcublas-13-2/copyright /licenses/NVIDIA-CUDA-EULA.txt
# The licences of CCCL.
COPY --from=cccl-licence /CCCL-LICENSE.txt /licenses/
# libcuda.so.1 is not here: the node's driver brings it. The nvidia runtime
# injects nothing unless NVIDIA_VISIBLE_DEVICES is set.
# MALLOC_ARENA_MAX: glibc otherwise gives the server's threads heaps of their
# own, which keep freed memory (SETTINGS.md, "Memory").
ENV LD_LIBRARY_PATH=/opt/cuda/lib \
    NVIDIA_VISIBLE_DEVICES=all \
    MALLOC_ARENA_MAX=2
USER 65532:65532
WORKDIR /tmp
EXPOSE 8080
ENTRYPOINT ["/usr/local/bin/whisper-server"]

# The settings were measured: whisper/SETTINGS.md. --max-decoded-bytes is about
# 5 hours of mono sound, so that a longer recording is answered 413 before the
# chart's memory runs out.
FROM runtime AS final
COPY --from=model /models/ /models/
CMD ["--host", "0.0.0.0", "--port", "8080", \
     "--inference-path", "/v1/audio/transcriptions", \
     "--model", "/models/model.bin", "--language", "auto", \
     "--vad", "--vad-model", "/models/vad.bin", \
     "-vt", "0.3", "-vp", "300", "-vsd", "500", \
     "-mc", "0", "--no-language-probabilities", "-t", "1", \
     "--convert", "--tmp-dir", "/tmp", "--max-decoded-bytes", "600000000"]

# ---- checks; none of this is in the image ----

# The release gate (scripts/release-gate.sh) and the library check. Both only
# read the files of the image.
FROM toolchain AS gate
COPY --from=final / /image/
COPY scripts/check-libs.sh scripts/release-gate.sh /checks/
RUN bash /checks/release-gate.sh /image /nvidia-ref \
 && test -s /image/licenses/CCCL-LICENSE.txt \
 && bash /checks/check-libs.sh /image \
      /usr/local/bin/whisper-server /usr/local/bin/ffmpeg \
      /opt/cuda/lib/libcudart.so.13 /opt/cuda/lib/libcublas.so.13 /opt/cuda/lib/libcublasLt.so.13 \
 && touch /passed

# The server is not started here and NVIDIA's libraries are not loaded: the CUDA
# EULA is for systems with NVIDIA GPUs.
FROM final AS smoke
ARG VAD_SHA256
ARG MODEL_SHA256
COPY --from=gate /passed /smoke/gate-passed
COPY --from=no-gpu-test /passed /smoke/no-gpu-passed
COPY --from=smoke-audio /audio/ /smoke/audio/
COPY whisper/smoke.sh /smoke/smoke.sh
# Runs as the image's user, which the script checks.
RUN --network=none ["/bin/bash", "/smoke/smoke.sh"]

# The Debian packages of the image, as the image itself lists them.
FROM final AS packages
COPY --chmod=0644 scripts/debian-sources.sh /tmp/debian-sources.sh
RUN ["/bin/sh", "/tmp/debian-sources.sh", "list", "/tmp/packages"]

# The source package of each of them. Sources are the same for every
# architecture, so this runs on the build machine's own.
FROM --platform=$BUILDPLATFORM ${BASE_IMAGE} AS source-fetch
COPY scripts/debian-sources.sh /debian-sources.sh
COPY --from=packages /tmp/packages /packages
RUN ["/bin/sh", "/debian-sources.sh", "fetch", "/packages", "/source/debian"]

# The sources of every Debian package in the image and of FFmpeg, with the
# build recipe.
FROM scratch AS source
COPY --from=source-fetch /source/ /
COPY --from=ffmpeg-source /ffmpeg.tar.xz /ffmpeg/
COPY LICENSE .dockerignore /recipe/
COPY scripts/ /recipe/scripts/
COPY whisper/ /recipe/whisper/

FROM final AS image
ARG RELEASE=dev
ARG REVISION=unknown
LABEL org.opencontainers.image.title="whisper-server" \
      org.opencontainers.image.source="https://github.com/opwerm/model-servers" \
      org.opencontainers.image.version="$RELEASE" \
      org.opencontainers.image.revision="$REVISION" \
      org.opencontainers.image.licenses="MIT AND GPL-2.0-only AND GPL-2.0-or-later AND GPL-3.0-or-later AND LGPL-2.1-or-later AND Apache-2.0 AND Apache-2.0 WITH LLVM-exception AND BSD-3-Clause AND BSL-1.0 AND LicenseRef-NVIDIA-CUDA-EULA" \
      org.opencontainers.image.description="whisper.cpp server with CUDA for a Jetson Orin. The NVIDIA files in /opt/cuda/lib are not MIT: see /licenses/NVIDIA.md"
