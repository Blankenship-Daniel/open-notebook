#!/bin/sh
# Open Notebook container entrypoint.
#
# Installs the OPT-IN heavy extraction runtimes (Docling, Crawl4AI local) when the
# operator enables them via env vars, then hands off to CMD (supervisord).
#
#   OPEN_NOTEBOOK_ENABLE_DOCLING=true   -> content-core[docling]  (Docling engine, OCR, image sources)
#   OPEN_NOTEBOOK_ENABLE_CRAWL4AI=true  -> content-core[crawl4ai] + Chromium  (local JS rendering)
#
# Design (see docs/7-DEVELOPMENT/decisions/ADR-007-optin-runtimes.md):
#   - Blocking: installs finish before api/worker/frontend start.
#   - Degrade, don't die: a failed install logs LOUDLY and boot continues; the
#     runtime is simply reported unavailable by GET /api/capabilities.
#   - Caches persist on the /app/data volume (UV_CACHE_DIR, PLAYWRIGHT_BROWSERS_PATH,
#     HF_HOME), so a second boot reinstalls from cache instead of re-downloading.
#   - The venv itself lives in the image layer (ephemeral per container), so we
#     probe the actual venv each boot and reinstall when a fresh container lacks
#     the extra. This is immune to Python-version bumps in the base image.
#   - Installs use UV_DEFAULT_INDEX (baked at build time from the same build
#     arg, overridable at runtime) so they work behind a PyPI mirror.
#
# Privilege drop (OPEN_NOTEBOOK_RUN_AS_ROOT):
#   This script itself must run as root: `uv pip install` writes the venv and
#   `playwright install --with-deps` uses apt. The application programs
#   (api, worker, frontend) do not need root, so after the installs we hand
#   /app/data to the unprivileged `app` user (uid 1000, created in the
#   Dockerfile) and tell supervisord to run them as that user.
#     - unset / ""  (default): drop to `app` if /app/data is writable by it after
#                   the chown; otherwise stay root and say so. Rootless Podman
#                   bind mounts are the usual reason this falls back: the host
#                   directory is owned by the host user, which maps to root
#                   inside the container, so uid 1000 cannot write it.
#     - true:       always run as root (previous behaviour).
#     - false:      always drop to `app`, even if the data dir looks unwritable
#                   (loud warning; the app will fail on its first write).
#
# POSIX /bin/sh (dash) compatible — no bashisms.

VENV_PY="/app/.venv/bin/python"
APP_USER="app"
APP_HOME="/home/app"
DATA_DIR="/app/data"
SUPERVISOR_CONF="/etc/supervisor/conf.d/supervisord.conf"

# Chromium's system libraries (installed via apt by `playwright install --with-deps`)
# live in the CONTAINER filesystem, which resets per container — so this marker
# lives there too (NOT on the volume), making --with-deps run once per container.
PLAYWRIGHT_DEPS_STAMP="/app/.playwright-system-deps.done"

log() { echo "[entrypoint] $*"; }

is_true() {
    case "$(printf '%s' "$1" | tr '[:upper:]' '[:lower:]')" in
        1 | true | yes | on) return 0 ;;
        *) return 1 ;;
    esac
}

is_false() {
    case "$(printf '%s' "$1" | tr '[:upper:]' '[:lower:]')" in
        0 | false | no | off) return 0 ;;
        *) return 1 ;;
    esac
}

has_module() {
    "$VENV_PY" -c "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('$1') else 1)" 2>/dev/null
}

# Pin the extra to the base install's content-core version so its transitive deps
# stay compatible with what's already locked in the image.
ccore_version() {
    "$VENV_PY" -c "import importlib.metadata as m; print(m.version('content-core'))" 2>/dev/null
}

# Ensure the cache directories exist on the (possibly freshly mounted) volume.
mkdir -p "${UV_CACHE_DIR:-/app/data/.cache/uv}" \
    "${PLAYWRIGHT_BROWSERS_PATH:-/app/data/.cache/playwright}" \
    "${HF_HOME:-/app/data/.cache/huggingface}" 2>/dev/null || true

CCORE_VERSION="$(ccore_version)"
INSTALLS_RAN=0

if [ -n "$UV_DEFAULT_INDEX" ] && [ "$UV_DEFAULT_INDEX" != "https://pypi.org/simple" ]; then
    log "Opt-in runtime installs (if any) will use the PyPI index at $UV_DEFAULT_INDEX"
fi

# ---------------------------------------------------------------------------
# Docling
# ---------------------------------------------------------------------------
if is_true "$OPEN_NOTEBOOK_ENABLE_DOCLING"; then
    if has_module docling; then
        log "Docling already installed; skipping."
    elif [ -z "$CCORE_VERSION" ]; then
        log "WARNING: could not determine content-core version; skipping Docling install."
    else
        log "Installing Docling (first start; this pulls a large ML stack — several hundred MB to a few GB — and can take several minutes)..."
        INSTALLS_RAN=1
        if uv pip install --python "$VENV_PY" "content-core[docling]==${CCORE_VERSION}"; then
            log "Docling installed. The Docling engine, OCR and image sources are now available."
        else
            log "WARNING: Docling install FAILED. Booting without it — the Docling engine, OCR and image sources will be unavailable. Fix connectivity and restart to retry."
        fi
    fi
fi

# ---------------------------------------------------------------------------
# Crawl4AI (local). A remote server via CRAWL4AI_API_URL needs no local install.
# ---------------------------------------------------------------------------
if is_true "$OPEN_NOTEBOOK_ENABLE_CRAWL4AI"; then
    if [ -n "$CRAWL4AI_API_URL" ]; then
        log "CRAWL4AI_API_URL is set; using the remote Crawl4AI service (no local install)."
    else
        if has_module crawl4ai; then
            log "Crawl4AI package already installed."
        elif [ -z "$CCORE_VERSION" ]; then
            log "WARNING: could not determine content-core version; skipping Crawl4AI install."
        else
            log "Installing Crawl4AI local runtime (first start; also downloads a Chromium browser ~150MB)..."
            INSTALLS_RAN=1
            if uv pip install --python "$VENV_PY" "content-core[crawl4ai]==${CCORE_VERSION}"; then
                log "Crawl4AI package installed."
            else
                log "WARNING: Crawl4AI install FAILED. Booting without local Crawl4AI — set CRAWL4AI_API_URL to use a remote server instead."
            fi
        fi

        # Ensure the Chromium browser (persisted on the volume) and its system
        # libraries (container FS, once per container) are present.
        if has_module crawl4ai; then
            if [ -f "$PLAYWRIGHT_DEPS_STAMP" ]; then
                if "$VENV_PY" -m playwright install chromium >/dev/null 2>&1; then
                    log "Chromium browser ready."
                else
                    log "WARNING: 'playwright install chromium' failed; local Crawl4AI may not render pages."
                fi
            else
                log "Installing Chromium browser + system libraries (one-time for this container)..."
                INSTALLS_RAN=1
                if "$VENV_PY" -m playwright install --with-deps chromium; then
                    touch "$PLAYWRIGHT_DEPS_STAMP"
                    log "Chromium browser + system libraries ready."
                else
                    log "WARNING: 'playwright install --with-deps chromium' failed; local Crawl4AI may not render pages."
                fi
            fi
        fi
    fi
fi

# ---------------------------------------------------------------------------
# Privilege drop for the application programs (see header).
# ---------------------------------------------------------------------------
# Reset any `user=` lines a previous boot of this same container inserted, so
# the edit below is idempotent across `docker restart`.
sed -i "/^user=${APP_USER}\$/d" "$SUPERVISOR_CONF" 2>/dev/null || true

data_writable_by_app() {
    su "$APP_USER" -s /bin/sh -c "test -w '$DATA_DIR' && touch '$DATA_DIR/.rw-probe' && rm -f '$DATA_DIR/.rw-probe'" >/dev/null 2>&1
}

RUN_AS="root"
if [ "$(id -u)" != "0" ]; then
    RUN_AS="uid $(id -u) (container started without root; supervisord programs inherit it)"
elif is_true "$OPEN_NOTEBOOK_RUN_AS_ROOT"; then
    log "OPEN_NOTEBOOK_RUN_AS_ROOT=true: application processes run as root."
elif ! id "$APP_USER" >/dev/null 2>&1; then
    log "WARNING: user '$APP_USER' does not exist in this image; application processes run as root."
else
    # Hand the data volume to the app user (only when it is not writable by
    # it already, so a steady-state boot does not re-walk the whole volume).
    # NOTE for rootless Podman on Linux: this chown succeeds by remapping the
    # files to a subordinate uid of the host user, who then needs
    # `podman unshare` to touch them directly. Set OPEN_NOTEBOOK_RUN_AS_ROOT=true
    # before the first boot to keep the previous root-owned layout instead.
    # Errors are not fatal — the writability probe below decides.
    if ! data_writable_by_app; then
        chown -R "$APP_USER:$APP_USER" "$DATA_DIR" 2>/dev/null \
            || log "NOTE: chown of $DATA_DIR to $APP_USER did not fully succeed (common on read-only or virtiofs bind mounts)."
    fi
    if [ "$INSTALLS_RAN" = "1" ]; then
        chown -R "$APP_USER:$APP_USER" /app/.venv 2>/dev/null || true
    fi
    if data_writable_by_app; then
        RUN_AS="$APP_USER"
    elif is_false "$OPEN_NOTEBOOK_RUN_AS_ROOT"; then
        log "WARNING: OPEN_NOTEBOOK_RUN_AS_ROOT=false but $DATA_DIR is NOT writable by '$APP_USER'. Dropping privileges anyway as requested; expect write failures. Fix the volume's ownership (uid 1000) or unset OPEN_NOTEBOOK_RUN_AS_ROOT to auto-detect."
        RUN_AS="$APP_USER"
    else
        log "NOTE: $DATA_DIR is not writable by the unprivileged '$APP_USER' user (typical for rootless Podman bind mounts, where the host directory maps to container root). Falling back to running application processes as root. Set OPEN_NOTEBOOK_RUN_AS_ROOT=true to silence this, or make the volume writable by uid 1000 to drop privileges."
    fi
fi

if [ "$RUN_AS" = "$APP_USER" ]; then
    # GNU sed: append `user=app` right after each application program header.
    sed -i "/^\[program:\(api\|worker\|frontend\)\]\$/a user=${APP_USER}" "$SUPERVISOR_CONF"
    # supervisord does not reset HOME when switching uid; give the children a
    # writable one (tools such as uv/node/playwright look there for dotfiles).
    export HOME="$APP_HOME"
    log "Application processes (api, worker, frontend) will run as user '$APP_USER' (uid $(id -u "$APP_USER"))."
else
    log "Application processes will run as $RUN_AS."
fi

log "Starting Open Notebook."
exec "$@"
