"""
Pytest configuration file.

This file ensures that the project root is in the Python path,
allowing tests to import from the api and open_notebook modules.

The developer's ``.env`` is deliberately NOT loaded here: tests must not
depend on (or leak) real local secrets, database hosts or provider keys.
For the same reason ``SURREAL_URL`` is pinned to a closed local port.
Tests that need a specific environment set it explicitly with
``monkeypatch.setenv``.
"""

import os
import sys
from pathlib import Path

# Ensure password auth is disabled for tests BEFORE any imports
# The PasswordAuthMiddleware skips auth when this env var is not set
# Set to empty string instead of deleting to prevent it from being reloaded
os.environ["OPEN_NOTEBOOK_PASSWORD"] = ""
# A stray *_FILE from the shell would make the middleware fail closed and
# break every API test.
os.environ.pop("OPEN_NOTEBOOK_PASSWORD_FILE", None)

# The suite must never reach a real SurrealDB: with nothing set, the
# repository defaults to ws://localhost:8000 with root/root, which is exactly
# where a local deployment listens. Point it at a closed local port so any
# database access a test forgot to mock fails fast instead of reading (or
# writing) live data. Tests of the URL helpers set these with monkeypatch.
os.environ["SURREAL_URL"] = "ws://127.0.0.1:1/rpc"
for _var in ("SURREAL_ADDRESS", "SURREAL_PORT"):
    os.environ.pop(_var, None)

# Add the project root to the Python path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

# Several dependencies (surreal_commands, content_core, moviepy) call
# ``load_dotenv()`` at import time with no path. python-dotenv then walks UP
# the directory tree and would load a ``.env`` from a parent directory - e.g. a
# deployment wrapper repo - into the test process. Pin dotenv to this
# project's own ``.env`` (which is normally absent) so tests only ever see
# what they set themselves. Done before any import that could trigger it.
import dotenv  # noqa: E402
import dotenv.main as _dotenv_main  # noqa: E402

_PROJECT_DOTENV = str(project_root / ".env")
_orig_load_dotenv = _dotenv_main.load_dotenv


def _project_only_find_dotenv(*_args, **_kwargs) -> str:
    return _PROJECT_DOTENV if os.path.exists(_PROJECT_DOTENV) else ""


def _project_only_load_dotenv(dotenv_path=None, *args, **kwargs):
    return _orig_load_dotenv(dotenv_path or _PROJECT_DOTENV, *args, **kwargs)


for _mod in (dotenv, _dotenv_main):
    _mod.find_dotenv = _project_only_find_dotenv  # type: ignore[attr-defined]
    _mod.load_dotenv = _project_only_load_dotenv  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------
# Offline DNS. Source-URL validation and ingestion resolve hostnames for real
# (SSRF pinning), which made the suite depend on the network - on a corporate
# resolver even example.com is NXDOMAIN. Resolve IP literals and localhost
# normally, map every other hostname to a fixed public address. Tests that
# need specific behaviour (link-local, unresolvable, ...) patch
# ``open_notebook.utils.url_validation.socket.getaddrinfo`` themselves, which
# takes precedence over this fixture.
import ipaddress  # noqa: E402
import socket  # noqa: E402

import pytest  # noqa: E402

_REAL_GETADDRINFO = socket.getaddrinfo
_OFFLINE_PUBLIC_IP = "93.184.216.34"
import httpx as _httpx  # noqa: E402

_REAL_ASYNC_CLIENT = _httpx.AsyncClient


def _offline_getaddrinfo(host, port, *args, **kwargs):
    if isinstance(host, bytes):
        host = host.decode()
    bare = (host or "").strip("[]")
    try:
        ipaddress.ip_address(bare)
        return _REAL_GETADDRINFO(host, port, *args, **kwargs)
    except ValueError:
        pass
    if bare in ("localhost", "") or bare.endswith(".localhost"):
        return _REAL_GETADDRINFO(host, port, *args, **kwargs)
    return [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", (_OFFLINE_PUBLIC_IP, port or 0))
    ]


@pytest.fixture(autouse=True)
def _offline_dns(monkeypatch):
    monkeypatch.setattr(
        "open_notebook.utils.url_validation.socket.getaddrinfo", _offline_getaddrinfo
    )
    yield


class _OfflineAsyncClient:
    """Stand-in for ``httpx.AsyncClient`` in the ingestion resolver: every
    request fails immediately with ``ConnectError`` so tests never wait out
    the per-hop timeout. Tests that exercise redirect handling pass an
    ``httpx.MockTransport`` instead."""

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def aclose(self):
        return None

    async def request(self, method, url, *args, **kwargs):
        import httpx

        raise httpx.ConnectError(f"offline test environment: {method} {url}")

    async def head(self, url, *args, **kwargs):
        return await self.request("HEAD", url)

    async def get(self, url, *args, **kwargs):
        return await self.request("GET", url)


def _offline_or_mocked_client(*args, **kwargs):
    """Honour an injected ``httpx.MockTransport`` (SSRF tests script the
    redirect chain that way); anything else - i.e. the resolver's own DNS-
    pinning transport - goes to the offline stub. Patched via the resolver's
    ``_ASYNC_CLIENT_FACTORY`` so the global ``httpx.AsyncClient`` is untouched."""
    import httpx

    if isinstance(kwargs.get("transport"), httpx.MockTransport):
        return _REAL_ASYNC_CLIENT(*args, **kwargs)
    return _OfflineAsyncClient(*args, **kwargs)


@pytest.fixture(autouse=True)
def _offline_http_hops(monkeypatch):
    monkeypatch.setattr(
        "open_notebook.utils.url_validation._ASYNC_CLIENT_FACTORY",
        _offline_or_mocked_client,
    )
    yield
