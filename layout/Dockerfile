# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
#
# layout-server: PP-DocLayoutV4 on the processor. amd64 and arm64. The build
# context is the root of the repository.
#
# Targets:
#   image    the server with its model (the default, the last stage)
#   smoke    the same plus the checks; the build fails if one fails
#   source   the source of glibc and the recipe, for a release

# Build and runtime use the same Debian, so the Python is the same.
ARG BASE_IMAGE=docker.io/library/debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979

# The model's pins, checked at download and again by the smoke test.
ARG MODEL_REV=beb3488e0d7f3a3610d5dc9c2277de8fbdf40d1c
ARG MODEL_SHA256=47e158c877ba082674a00463e01a52aa84917f3ba5a2c77731688c85eb4b6e75

FROM ${BASE_IMAGE} AS fetch
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
RUN apt-get -o Acquire::Retries=5 update \
 && apt-get -o Acquire::Retries=5 install -y --no-install-recommends ca-certificates curl \
 && rm -rf /var/lib/apt/lists/*

FROM fetch AS model
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
ARG MODEL_REV
ARG MODEL_SHA256
RUN mkdir -m 0755 /models \
 && curl -fsSL --retry 8 --retry-all-errors --retry-delay 15 --connect-timeout 30 \
      -o /models/inference.onnx "https://huggingface.co/PaddlePaddle/PP-DocLayoutV4_onnx/resolve/${MODEL_REV}/inference.onnx" \
 && echo "${MODEL_SHA256}  /models/inference.onnx" | sha256sum -c - \
 && chmod 0444 /models/inference.onnx

FROM ${BASE_IMAGE} AS wheels
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
RUN apt-get -o Acquire::Retries=5 update \
 && apt-get -o Acquire::Retries=5 install -y --no-install-recommends ca-certificates python3 python3-pip \
 && rm -rf /var/lib/apt/lists/*
COPY layout/requirements.txt /requirements.txt
RUN python3 -m pip install --no-cache-dir --require-hashes --no-deps --only-binary=:all: \
      --target /opt/site -r /requirements.txt

FROM ${BASE_IMAGE} AS runtime
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
RUN apt-get -o Acquire::Retries=5 update \
 && apt-get -o Acquire::Retries=5 install -y --no-install-recommends python3 python3-numpy python3-pil \
 && rm -rf /var/lib/apt/lists/* \
 && find / -xdev -type f -perm /6000 -exec chmod a-s {} +
COPY --from=wheels /opt/site/                  /opt/site/
COPY layout/server.py layout/pieces.py layout/resize.py /opt/layout/
# The licences of everything above. Debian's own stay in /usr/share/doc.
COPY layout/LICENSES/                          /licenses/
COPY LICENSE                                   /licenses/model-servers-MIT.txt
# The notices as the onnxruntime wheel carries them. The copied files have the
# modes of the checkout; nobody but root may write them.
RUN cp /opt/site/onnxruntime/ThirdPartyNotices.txt /licenses/onnxruntime-ThirdPartyNotices.txt \
 && python3 -m compileall -q /opt/site /opt/layout \
 && chmod -R u=rwX,go=rX /opt /licenses
# onnxruntime sends nothing (server.py sets it too).
ENV PYTHONPATH=/opt/site \
    PYTHONDONTWRITEBYTECODE=1 \
    ORT_DISABLE_TELEMETRY=1
USER 65532:65532
WORKDIR /
EXPOSE 8080
ENTRYPOINT ["/usr/bin/python3", "/opt/layout/server.py"]

FROM runtime AS final
COPY --from=model /models/ /models/
CMD ["--listen", "0.0.0.0:8080"]

# ---- checks; none of this is in the image ----

FROM final AS smoke
ARG MODEL_SHA256
COPY layout/smoke.sh layout/smoke.py layout/test.py /smoke/
# Runs as the image's user, which the script checks.
RUN --network=none ["/bin/bash", "/smoke/smoke.sh"]

# The source of glibc, with the build recipe.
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
COPY LICENSE .dockerignore /recipe/
COPY layout/ /recipe/layout/

FROM final AS image
ARG RELEASE=dev
ARG REVISION=unknown
LABEL org.opencontainers.image.title="layout-server" \
      org.opencontainers.image.source="https://github.com/opwerm/model-servers" \
      org.opencontainers.image.version="$RELEASE" \
      org.opencontainers.image.revision="$REVISION" \
      org.opencontainers.image.licenses="MIT AND Apache-2.0" \
      org.opencontainers.image.description="The blocks of a scanned page and their reading order (PP-DocLayoutV4, processor). Licences of all parts: /licenses and /usr/share/doc"
