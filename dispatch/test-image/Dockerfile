# Test image for the dispatcher's local path (ADR-030 step 4b). Built by
# dispatch/local.py from main's lock files only (pyproject.toml, uv.lock,
# .python-version, web/package.json, web/package-lock.json, web/.npmrc); the model's
# diff never reaches the build. Tests run with --network none.
# Pinned by digest (python:3.14-slim 2026-11-27, node:22-slim 2026-11-28); bump on purpose.
FROM node:22-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb AS node

FROM python:3.14-slim@sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604
RUN apt-get update && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*
# Node 22 (web/ needs >=22): the binary and npm from the pinned node image.
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/npm
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx
RUN pip install --no-cache-dir uv==0.13.8
ENV UV_PROJECT_ENVIRONMENT=/venv \
    UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy
WORKDIR /deps
COPY pyproject.toml uv.lock .python-version ./
# The dev group (default) and the dispatch group (cryptography, used by tests/dispatch).
RUN uv sync --locked --no-install-project --group dispatch && rm -rf /root/.cache
# Web dependencies, baked in from main's lock file with install scripts off (.npmrc),
# so the container needs no network. The hashes let the test run refuse a staged
# web/ whose lock files differ from the ones installed here.
COPY web/package.json web/package-lock.json web/.npmrc ./web/
RUN cd web && npm ci --ignore-scripts --no-audit --no-fund && rm -rf /root/.npm \
    && sha256sum package.json package-lock.json .npmrc > /deps/web.sha256
ENV PATH=/venv/bin:$PATH
