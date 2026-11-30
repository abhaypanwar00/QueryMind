# syntax=docker/dockerfile:1

# 1. Build the web app.
FROM node:26-slim AS ui
WORKDIR /ui
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# 2. The Python service, which serves the API and the built web app.
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    QUERYMIND_DATA_DIR=/data \
    QUERYMIND_CACHE_DIR=/data/.cache

RUN useradd --create-home --uid 1000 querymind \
    && mkdir /data /app /app/demo \
    && chown querymind /data /app/demo

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install ".[groq]"
COPY --from=ui /ui/dist ./frontend/dist
COPY docker/entrypoint.sh /usr/local/bin/querymind-entrypoint
RUN chmod 755 /usr/local/bin/querymind-entrypoint

USER querymind
# Fetch the local embedding model now, so the first question does not wait for an 80 MB download.
RUN python -c "from chromadb.utils.embedding_functions import DefaultEmbeddingFunction as E; E()(['ready'])"
# Build the demo database once; the entrypoint copies it into the data folder on first start.
RUN querymind demo-db --path /app/demo/retail.sqlite

VOLUME /data
EXPOSE 8000
ENTRYPOINT ["querymind-entrypoint"]
