# syntax=docker/dockerfile:1.7
FROM python:3.12-slim-bookworm

ENV API_HOST=0.0.0.0 \
    API_PORT=4000 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    XDG_CACHE_HOME=/var/cache/outpost

RUN apt-get update \
    && apt-get install --no-install-recommends -y ca-certificates fontconfig tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml ./
COPY app ./app
RUN python -m pip install --no-cache-dir . \
    && useradd --create-home --uid 10001 --shell /usr/sbin/nologin outpost \
    && install -d -o outpost -g outpost /var/cache/outpost

USER outpost

EXPOSE 4000
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:4000/api/v1/health/ready', timeout=3)"

CMD ["outpost-api"]
