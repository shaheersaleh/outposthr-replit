# syntax=docker/dockerfile:1.7
FROM python:3.12-slim-bookworm

ARG TARGETARCH
ARG TECTONIC_VERSION=0.16.9

ENV API_HOST=0.0.0.0 \
    API_PORT=4000 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    XDG_CACHE_HOME=/var/cache/outpost

RUN apt-get update \
    && apt-get install --no-install-recommends -y ca-certificates curl fontconfig poppler-utils tesseract-ocr \
    && case "$TARGETARCH" in \
         amd64) TECTONIC_TARGET="x86_64-unknown-linux-musl"; TECTONIC_SHA256="60b13a0826ae7ad9ce34b4a2df06bff2cfcfa6dda8a915477c0cbb84e1a4a902" ;; \
         arm64) TECTONIC_TARGET="aarch64-unknown-linux-musl"; TECTONIC_SHA256="f9aa39017dbd51f111fdb93dda222178cbe51c8193508fc567b523cc74fff9c1" ;; \
         *) echo "Unsupported production architecture: $TARGETARCH" >&2; exit 1 ;; \
       esac \
    && TECTONIC_ARCHIVE="tectonic-${TECTONIC_VERSION}-${TECTONIC_TARGET}.tar.gz" \
    && curl -fsSL "https://github.com/tectonic-typesetting/tectonic/releases/download/tectonic%40${TECTONIC_VERSION}/${TECTONIC_ARCHIVE}" -o "/tmp/${TECTONIC_ARCHIVE}" \
    && echo "${TECTONIC_SHA256}  /tmp/${TECTONIC_ARCHIVE}" | sha256sum -c - \
    && tar -xzf "/tmp/${TECTONIC_ARCHIVE}" -C /usr/local/bin tectonic \
    && chmod 0755 /usr/local/bin/tectonic \
    && rm -f "/tmp/${TECTONIC_ARCHIVE}" \
    && apt-get purge -y --auto-remove curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml ./
COPY app ./app
RUN python -m pip install --no-cache-dir . \
    && useradd --create-home --uid 10001 --shell /usr/sbin/nologin outpost \
    && install -d -o outpost -g outpost /var/cache/outpost

COPY --chown=outpost:outpost docker/warm_tectonic.py /tmp/warm_tectonic.py
USER outpost
RUN python /tmp/warm_tectonic.py \
    && rm -f /tmp/warm_tectonic.py

EXPOSE 4000
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:4000/api/v1/health/ready', timeout=3)"

CMD ["outpost-api"]
