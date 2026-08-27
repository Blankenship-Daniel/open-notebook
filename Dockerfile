# Single source of truth for both published image variants:
#   - regular (multi-container, SurrealDB external): default build / --target runtime
#   - single-container (app + SurrealDB):            --target single
# Shared stages below guarantee that fixes (tiktoken pre-cache, env defaults,
# npm retry logic, ...) apply to both variants at once.

# Stage 1: Frontend builder
# Same Debian release (trixie) as the python runtime base below: the `node`
# binary built here is copied into the runtime image, so both must share a
# glibc generation. `RUN node --version` in the runtime stage enforces it.
FROM node:22-trixie-slim AS frontend-builder
WORKDIR /app/frontend

# Copy dependency files first to leverage cache
COPY frontend/package.json frontend/package-lock.json ./
ARG NPM_REGISTRY=https://registry.npmjs.org/
# Set to "always" when NPM_REGISTRY is a private mirror, so lockfile entries
# resolved against other hosts (e.g. registry.npmmirror.com) are rewritten too.
ARG NPM_REPLACE_REGISTRY_HOST=npmjs
RUN npm config set registry ${NPM_REGISTRY} \
 && npm config set replace-registry-host ${NPM_REPLACE_REGISTRY_HOST} \
 && npm config set fetch-retries 5 \
 && npm config set fetch-retry-mintimeout 20000 \
 && npm config set fetch-retry-maxtimeout 120000
# Retry npm ci to survive transient registry ECONNRESETs, which are common on
# the QEMU-emulated arm64 leg of the multi-arch build.
RUN i=0; until npm ci; do \
      i=$((i+1)); \
      if [ "$i" -ge 5 ]; then echo "npm ci failed after $i attempts"; exit 1; fi; \
      echo "npm ci failed (attempt $i); retrying in 15s"; sleep 15; \
    done

# Copy the rest of the frontend source and build.
# BUILD_TIME (ISO-8601 UTC, e.g. `--build-arg BUILD_TIME=$(date -u +%Y-%m-%dT%H:%M:%SZ)`)
# is inlined by `next build` as NEXT_PUBLIC_BUILD_TIME so the UI can report a
# real build timestamp instead of the page-load time.
COPY frontend/ ./
ARG BUILD_TIME
ENV NEXT_PUBLIC_BUILD_TIME=$BUILD_TIME
RUN npm run build

# Shared Python base: optional Debian mirror override for networks where
# deb.debian.org (Fastly CNAME) does not resolve. Unset = stock sources.
# An empty DEBIAN_SECURITY_MIRROR falls back to the stock security host.
FROM python:3.12-slim-trixie AS python-base
ARG DEBIAN_MIRROR
ARG DEBIAN_SECURITY_MIRROR=http://security.debian.org/debian-security
RUN if [ -n "$DEBIAN_MIRROR" ]; then \
      f=/etc/apt/sources.list.d/debian.sources; \
      grep -q '^URIs: http://deb.debian.org/debian$' "$f" \
        && grep -q '^URIs: http://deb.debian.org/debian-security$' "$f" \
        || { echo "ERROR: unexpected format in $f; refusing to rewrite apt sources for DEBIAN_MIRROR" >&2; cat "$f" >&2; exit 1; }; \
      sed -i -e "s|^URIs: http://deb.debian.org/debian-security$|URIs: ${DEBIAN_SECURITY_MIRROR:-http://security.debian.org/debian-security}|" \
             -e "s|^URIs: http://deb.debian.org/debian$|URIs: ${DEBIAN_MIRROR}|" \
             "$f"; \
      grep -q "^URIs: ${DEBIAN_MIRROR}$" "$f" \
        || { echo "ERROR: DEBIAN_MIRROR rewrite of $f did not take effect" >&2; cat "$f" >&2; exit 1; }; \
    fi

# Stage 2: Backend builder
FROM python-base AS backend-builder

# Install build dependencies (uv downloads pre-built wheels for most packages)
RUN apt-get update && apt-get upgrade -y && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

# Install uv (pinned; must match the runtime stage below so the venv layout agrees)
COPY --from=ghcr.io/astral-sh/uv:0.12.6 /uv /uvx /bin/

WORKDIR /app

# Set build optimization environment variables
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV UV_COMPILE_BYTECODE=1
ENV UV_LINK_MODE=copy
ENV UV_HTTP_TIMEOUT=120

# Copy dependency files and minimal package structure first for better layer caching
COPY pyproject.toml uv.lock ./
COPY open_notebook/__init__.py ./open_notebook/__init__.py

# Optional PyPI index mirror for networks that block pypi.org (unset/empty =
# https://pypi.org/simple). NOTE: the index only serves package METADATA; the
# wheels themselves are fetched from the absolute files.pythonhosted.org URLs
# recorded in uv.lock, so that host must ALSO be reachable (or the mirror must
# proxy it) for `uv sync --frozen` to succeed.
ARG UV_DEFAULT_INDEX
ENV UV_DEFAULT_INDEX=${UV_DEFAULT_INDEX:-https://pypi.org/simple}
# Install dependencies (this layer is cached unless dependencies change)
RUN uv sync --frozen --no-dev

# Pre-download tiktoken encoding so the app works offline (issue #264).
# /app/tiktoken-cache is intentionally outside /app/data/ so that volume mounts
# of /app/data (for user data persistence) do not hide the pre-baked encoding.
# config.py reads TIKTOKEN_CACHE_DIR from the environment to pick up this path.
ENV TIKTOKEN_CACHE_DIR=/app/tiktoken-cache
RUN mkdir -p /app/tiktoken-cache && \
    .venv/bin/python -c "import tiktoken; tiktoken.get_encoding('o200k_base')"

# Stage 3: SurrealDB binary (pinned to v2 to match docker-compose.yml; used by the single target only)
FROM surrealdb/surrealdb:v2 AS surreal-binary

# Stage 4: Shared runtime base (everything common to both variants)
FROM python-base AS runtime-base

# Install only runtime system dependencies (no build tools)
RUN apt-get update && apt-get upgrade -y && apt-get install -y --no-install-recommends \
    ffmpeg \
    supervisor \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Node.js for running the frontend: reuse the exact binary the frontend was
# built with instead of downloading from deb.nodesource.com (no network needed,
# guarantees build/runtime version parity). The standalone Next.js server only
# needs `node`, not npm.
COPY --from=frontend-builder /usr/local/bin/node /usr/local/bin/node
# Fail the BUILD (not the container at boot) if the copied binary cannot run
# against this stage's glibc, e.g. after a Debian-release drift between the
# frontend-builder and python-base images.
RUN node --version

# Install uv (same pin as backend-builder)
COPY --from=ghcr.io/astral-sh/uv:0.12.6 /uv /uvx /bin/

# Unprivileged user for the application processes. The entrypoint stays root
# (opt-in runtime installs need apt/pip) and drops api/worker/frontend to this
# user when the data volume is writable by it — see scripts/docker-entrypoint.sh
# and OPEN_NOTEBOOK_RUN_AS_ROOT.
RUN groupadd --gid 1000 app \
    && useradd --uid 1000 --gid app --create-home --home-dir /home/app --shell /usr/sbin/nologin app

WORKDIR /app

# Copy the virtual environment from the backend builder
COPY --from=backend-builder /app/.venv /app/.venv

# Copy only what the running application needs (explicit list instead of
# `COPY . /app` so tests, docs, lockfiles and frontend sources stay out of the
# image). pyproject.toml is read at runtime by /api/config for the version;
# uv.lock keeps `uv run --no-sync` self-consistent with the baked venv.
COPY api /app/api
COPY commands /app/commands
COPY open_notebook /app/open_notebook
COPY prompts /app/prompts
COPY scripts/docker-entrypoint.sh scripts/wait-for-api.sh scripts/supervisor_fatal_exit.py /app/scripts/
COPY run_api.py pyproject.toml uv.lock supervisord.conf supervisord.surrealdb.conf /app/

# Copy pre-downloaded tiktoken encoding from builder (outside /data/ — volume-mount safe)
COPY --from=backend-builder /app/tiktoken-cache /app/tiktoken-cache

# Copy built frontend from standalone output
COPY --from=frontend-builder /app/frontend/.next/standalone /app/frontend/
COPY --from=frontend-builder /app/frontend/.next/static /app/frontend/.next/static
COPY --from=frontend-builder /app/frontend/public /app/frontend/public

# Ensure uv uses the existing venv without attempting network operations
ENV UV_NO_SYNC=1
ENV VIRTUAL_ENV=/app/.venv
# Same index as the build so the entrypoint's opt-in installs
# (OPEN_NOTEBOOK_ENABLE_DOCLING / _CRAWL4AI) go through the mirror too.
# Override at `docker run -e` / compose time if the runtime network differs.
ARG UV_DEFAULT_INDEX
ENV UV_DEFAULT_INDEX=${UV_DEFAULT_INDEX:-https://pypi.org/simple}
# Point the app at the pre-baked tiktoken encoding (see open_notebook/config.py)
ENV TIKTOKEN_CACHE_DIR=/app/tiktoken-cache
# Bind the API to all interfaces (IPv4). Set API_HOST=:: for IPv6 dual-stack environments
ENV API_HOST=0.0.0.0

# Caches for the opt-in heavy extraction runtimes (Docling, Crawl4AI local).
# These live UNDER /app/data so the user's volume mount persists them across
# container restarts and upgrades: wheels (uv), the Chromium browser (playwright)
# and Docling's ML models (huggingface) are downloaded once, then reused.
# See scripts/docker-entrypoint.sh and docs/7-DEVELOPMENT/decisions/ADR-007-optin-runtimes.md.
ENV UV_CACHE_DIR=/app/data/.cache/uv
ENV PLAYWRIGHT_BROWSERS_PATH=/app/data/.cache/playwright
ENV HF_HOME=/app/data/.cache/huggingface

# Data directory (volume-mounted by users) and supervisor log directory.
# /app/frontend/.next/cache is where Next.js may write (image optimisation),
# so it is handed to the app user up front.
RUN mkdir -p /app/data /var/log/supervisor /app/frontend/.next/cache \
    && chown -R app:app /app/data /app/frontend/.next/cache \
    && chmod +x /app/scripts/wait-for-api.sh /app/scripts/docker-entrypoint.sh /app/scripts/supervisor_fatal_exit.py

# Copy supervisord configuration (shared programs: api, worker, frontend)
COPY supervisord.conf /etc/supervisor/conf.d/supervisord.conf

# Expose ports for Frontend and API
EXPOSE 8502 5055

# Container-level health: the API's /health endpoint. start-period covers the
# DB-wait backoff + migrations on first boot. Compose/orchestrators can key
# restarts and depends_on conditions off this.
HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
    CMD curl -fs http://localhost:5055/health || exit 1

# Runtime API URL Configuration
# The API_URL environment variable can be set at container runtime to configure
# where the frontend should connect to the API. This allows the same Docker image
# to work in different deployment scenarios without rebuilding.
#
# If not set, the system will auto-detect based on incoming requests.
# Set API_URL when using reverse proxies or custom domains.
#
# Example: docker run -e API_URL=https://your-domain.com/api ...

# The entrypoint installs any opt-in heavy runtimes (Docling, Crawl4AI local)
# enabled via OPEN_NOTEBOOK_ENABLE_* before handing off to CMD (supervisord).
ENTRYPOINT ["/app/scripts/docker-entrypoint.sh"]
CMD ["/usr/bin/supervisord", "-c", "/etc/supervisor/conf.d/supervisord.conf"]

# Stage 5: Single-container variant (adds SurrealDB on top of the shared runtime)
# Build with: docker build --target single .
FROM runtime-base AS single

# Install SurrealDB (copied from pinned v2 image to match docker-compose.yml)
COPY --from=surreal-binary /surreal /usr/local/bin/surreal

# SurrealDB data directory (volume-mounted by users)
RUN mkdir -p /mydata

# Enable the surrealdb program in supervisord (appended to the shared config)
RUN cat /app/supervisord.surrealdb.conf >> /etc/supervisor/conf.d/supervisord.conf

# Stage 6 (default): Regular multi-container image (SurrealDB runs externally).
# Kept last so a plain `docker build .` produces this variant.
FROM runtime-base AS runtime
