# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
#
# gigaam-server: GigaAM Multilingual v2 (e2e RNNT) with transcribe.cpp, on the
# processor. amd64 and arm64. The build context is the root of the repository.
#
# Targets:
#   image    the server with its models (the default, the last stage)
#   smoke    the same plus the checks; the build fails if one fails
#   source   the sources of the image's Debian packages and of FFmpeg, and the
#            recipe, for a release

# Build and runtime use the same Debian, so the C library is the same.
ARG BASE_IMAGE=docker.io/library/debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979

# Compile jobs.
ARG JOBS=4

# The models' pins, checked at download and again by the smoke test.
ARG MODEL_REV=900498822f139362454a97a487a9e9778ca57b01
ARG MODEL_SHA256=7918692c4479aef98a73df426df7d0487919676880f5ce667d8c484413cfaf03
ARG VAD_REV=9ffd54a1e1ee413ddf265af9913beaf518d1639b
ARG VAD_SHA256=2aa269b785eeb53a82983a20501ddf7c1d9c48e33ab63a41391ac6c9f7fb6987

# The decoder's source, the same as whisper-server's.
# renovate: datasource=github-tags depName=FFmpeg/FFmpeg extractVersion=^n(?<version>.+)$
ARG FFMPEG_VERSION=8.1.4
# Signature checked by hand against key FCF986EA15E6E293A5644F10B4322F04D67658D8.
ARG FFMPEG_SHA256=8155bdaf6640bfcec206d543a152832d1737a225eb64edf7d9e4f912f0f04bac

FROM ${BASE_IMAGE} AS fetch
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
RUN apt-get -o Acquire::Retries=5 update \
 && apt-get -o Acquire::Retries=5 install -y --no-install-recommends ca-certificates curl git xz-utils \
 && rm -rf /var/lib/apt/lists/*

FROM ${BASE_IMAGE} AS toolchain
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
RUN apt-get -o Acquire::Retries=5 update \
 && apt-get -o Acquire::Retries=5 install -y --no-install-recommends build-essential cmake ninja-build xz-utils \
 && rm -rf /var/lib/apt/lists/*

FROM fetch AS model
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
ARG MODEL_REV
ARG MODEL_SHA256
ARG VAD_REV
ARG VAD_SHA256
RUN mkdir -m 0755 /models \
 && curl -fsSL --retry 8 --retry-all-errors --retry-delay 15 --connect-timeout 30 \
      -o /models/model.gguf "https://huggingface.co/handy-computer/gigaam-multilingual-v2-e2e-rnnt-gguf/resolve/${MODEL_REV}/gigaam-multilingual-v2-e2e-rnnt-Q8_0.gguf" \
 && echo "${MODEL_SHA256}  /models/model.gguf" | sha256sum -c - \
 && curl -fsSL --retry 8 --retry-all-errors --retry-delay 15 --connect-timeout 30 \
      -o /models/vad.bin "https://huggingface.co/ggml-org/whisper-vad/resolve/${VAD_REV}/ggml-silero-v6.2.0.bin" \
 && echo "${VAD_SHA256}  /models/vad.bin" | sha256sum -c - \
 && chmod 0444 /models/model.gguf /models/vad.bin

FROM fetch AS ffmpeg-source
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
ARG FFMPEG_VERSION
ARG FFMPEG_SHA256
RUN curl -fsSL --retry 8 --retry-all-errors --retry-delay 15 --connect-timeout 30 \
      -o /ffmpeg.tar.xz "https://ffmpeg.org/releases/ffmpeg-${FFMPEG_VERSION}.tar.xz" \
 && echo "${FFMPEG_SHA256}  /ffmpeg.tar.xz" | sha256sum -c -

# A decoder for untrusted audio files, so it is built with almost nothing in it:
# no network, no playlists, no video, no external libraries, one protocol
# (file), and only the formats of speech. whisper-server's, plus MP4 and WebM.
FROM toolchain AS ffmpeg
ARG JOBS
COPY --from=ffmpeg-source /ffmpeg.tar.xz /src/ffmpeg.tar.xz
WORKDIR /src
RUN tar -xJf ffmpeg.tar.xz --strip-components=1 \
 && ./configure \
      --disable-everything --disable-autodetect --disable-network \
      --disable-doc --disable-debug --disable-ffplay --disable-ffprobe \
      --disable-avdevice --disable-swscale --disable-x86asm \
      --enable-protocol=file \
      --enable-demuxer=ogg,flac,mp3,wav,mov,matroska \
      --enable-parser=opus,vorbis,mpegaudio,flac,aac \
      --enable-decoder=opus,vorbis,mp3float,flac,aac,pcm_u8,pcm_s16le,pcm_s24le,pcm_s32le,pcm_f32le \
      --enable-encoder=pcm_f32le --enable-muxer=pcm_f32le \
      --enable-filter=aresample,aformat,anull \
 && make -j"${JOBS}" ffmpeg \
 && strip ffmpeg && ./ffmpeg -hide_banner -version

# transcribe.cpp (with its ggml) at the pinned commit, unchanged.
FROM fetch AS engine-source
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
# The commit, not the tag, is what is checked out. Change both together.
# renovate: datasource=github-tags depName=handy-computer/transcribe.cpp extractVersion=^v(?<version>.+)$
ARG TRANSCRIBE_VERSION=0.6.0
ARG TRANSCRIBE_COMMIT=fcdf11ce393741db1bf7a84c9d3b6d74c6684866
WORKDIR /src
RUN git init -q . \
 && for try in 1 2 3 4 5 6; do \
      git fetch -q --depth 1 https://github.com/handy-computer/transcribe.cpp "${TRANSCRIBE_COMMIT}" && break; \
      sleep $((try * 15)); \
    done \
 && git checkout -q FETCH_HEAD \
 && test "$(git rev-parse HEAD)" = "${TRANSCRIBE_COMMIT}" \
 && grep -qF "__version__ = \"${TRANSCRIBE_VERSION}\"" bindings/python/src/transcribe_cpp/__init__.py

# The processor only: no GPU backend is compiled. One module of ggml for each
# kind of processor, chosen when the server starts, so that the image runs on an
# old one and is fast on a new one.
FROM toolchain AS engine
ARG JOBS
COPY --from=engine-source /src /src
WORKDIR /src
# $ORIGIN is for the loader, not for this shell.
# hadolint ignore=SC2016
RUN cmake -S . -B build -G Ninja \
      -DCMAKE_BUILD_TYPE=Release \
      -DCMAKE_INSTALL_PREFIX=/opt/transcribe -DCMAKE_INSTALL_LIBDIR=lib \
      -DCMAKE_INSTALL_RPATH='$ORIGIN' -DCMAKE_BUILD_WITH_INSTALL_RPATH=ON \
      -DTRANSCRIBE_BUILD_SHARED=ON -DTRANSCRIBE_GGML_BACKEND_DL=ON -DGGML_CPU_ALL_VARIANTS=ON \
      -DTRANSCRIBE_VULKAN=OFF -DTRANSCRIBE_CUDA=OFF -DTRANSCRIBE_HIP=OFF -DTRANSCRIBE_USE_OPENMP=OFF \
      -DTRANSCRIBE_BUILD_TESTS=OFF -DTRANSCRIBE_BUILD_EXAMPLES=OFF -DTRANSCRIBE_BUILD_TOOLS=OFF \
 && cmake --build build -j"${JOBS}" \
 && cmake --install build \
 && mkdir -p /out/lib /out/site \
 && cp -P /opt/transcribe/lib/*.so* /out/lib/ \
 && cp -r bindings/python/src/transcribe_cpp /out/site/ \
 && strip --strip-unneeded /out/lib/*.so* \
 && ls -l /out/lib

FROM ${BASE_IMAGE} AS runtime
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
RUN apt-get -o Acquire::Retries=5 update \
 && apt-get -o Acquire::Retries=5 install -y --no-install-recommends python3 \
 && rm -rf /var/lib/apt/lists/* \
 && find / -xdev -type f -perm /6000 -exec chmod a-s {} +
COPY --from=ffmpeg /src/ffmpeg            /usr/local/bin/ffmpeg
COPY --from=engine /out/lib/              /opt/transcribe/lib/
COPY --from=engine /out/site/             /opt/transcribe/site/
COPY gigaam/server.py gigaam/pieces.py    /opt/gigaam/
# The licences of everything above. Debian's own stay in /usr/share/doc.
COPY gigaam/LICENSES/                     /licenses/
# The same FFmpeg and the same voice model as whisper-server's.
COPY whisper/LICENSES/FFmpeg-LGPL-2.1.txt whisper/LICENSES/FFmpeg-LICENSE.md whisper/LICENSES/Silero-VAD-MIT.txt /licenses/
COPY LICENSE                              /licenses/model-servers-MIT.txt
# The copied files have the modes of the checkout; nobody but root may write them.
RUN python3 -m compileall -q /opt \
 && chmod -R u=rwX,go=rX /opt /licenses
ENV PYTHONPATH=/opt/transcribe/site \
    PYTHONDONTWRITEBYTECODE=1 \
    TRANSCRIBE_LIBRARY=/opt/transcribe/lib/libtranscribe.so
USER 65532:65532
WORKDIR /
EXPOSE 8080
ENTRYPOINT ["/usr/bin/python3", "/opt/gigaam/server.py"]

FROM runtime AS final
COPY --from=model /models/ /models/
CMD ["--listen", "0.0.0.0:8080"]

# ---- checks; none of this is in the image ----

# Speech made here by espeak-ng, in every container the server reads, packed by
# Debian's ffmpeg. LONG_SECONDS is the length of the long recording.
FROM ${BASE_IMAGE} AS smoke-audio
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
ARG LONG_SECONDS=120
RUN apt-get -o Acquire::Retries=5 update \
 && apt-get -o Acquire::Retries=5 install -y --no-install-recommends espeak-ng ffmpeg \
 && rm -rf /var/lib/apt/lists/*
COPY gigaam/make-audio.sh /make-audio.sh
RUN bash /make-audio.sh /audio "${LONG_SECONDS}"

FROM final AS smoke
ARG MODEL_SHA256
ARG VAD_SHA256
COPY --from=smoke-audio /audio/ /smoke/audio/
COPY gigaam/smoke.sh gigaam/smoke.py gigaam/test.py /smoke/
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
COPY gigaam/ /recipe/gigaam/
COPY whisper/LICENSES/ /recipe/whisper/LICENSES/

FROM final AS image
ARG RELEASE=dev
ARG REVISION=unknown
LABEL org.opencontainers.image.title="gigaam-server" \
      org.opencontainers.image.source="https://github.com/opwerm/model-servers" \
      org.opencontainers.image.version="$RELEASE" \
      org.opencontainers.image.revision="$REVISION" \
      org.opencontainers.image.licenses="MIT AND LGPL-2.1-or-later AND BSL-1.0 AND Unicode-3.0" \
      org.opencontainers.image.description="Speech to text with GigaAM Multilingual v2 (transcribe.cpp, processor). Licences of all parts: /licenses; those of the Debian packages: /usr/share/doc"
