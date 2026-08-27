"""
Tests for api.auth.PasswordAuthMiddleware and the auth-dependent app setup
(ON-03 / ON-04).

Each test builds a fresh FastAPI app with the middleware so the password is
read from the environment set by ``monkeypatch`` for that test only.
"""

import importlib

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.auth as auth_module
from api.auth import PasswordAuthMiddleware

PASSWORD = "correct-horse-battery-staple"


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def make_client(clock=None, excluded_paths=None) -> TestClient:
    app = FastAPI()

    @app.get("/api/thing")
    async def thing():
        return {"ok": True}

    @app.get("/health")
    async def health():
        return {"status": "healthy"}

    kwargs = {}
    if clock is not None:
        kwargs["clock"] = clock
    app.add_middleware(
        PasswordAuthMiddleware,
        excluded_paths=excluded_paths or ["/health"],
        **kwargs,
    )
    return TestClient(app)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv("OPEN_NOTEBOOK_PASSWORD", raising=False)
    monkeypatch.delenv("OPEN_NOTEBOOK_PASSWORD_FILE", raising=False)


class TestPasswordChecks:
    def test_no_password_configured_disables_auth(self):
        client = make_client()
        assert client.get("/api/thing").status_code == 200

    def test_missing_header_401(self, monkeypatch):
        monkeypatch.setenv("OPEN_NOTEBOOK_PASSWORD", PASSWORD)
        client = make_client()
        response = client.get("/api/thing")
        assert response.status_code == 401
        assert response.headers["WWW-Authenticate"] == "Bearer"
        assert response.json()["detail"] == "Missing authorization header"

    def test_wrong_scheme_401(self, monkeypatch):
        monkeypatch.setenv("OPEN_NOTEBOOK_PASSWORD", PASSWORD)
        client = make_client()
        response = client.get(
            "/api/thing", headers={"Authorization": f"Basic {PASSWORD}"}
        )
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid authorization header format"

    def test_wrong_password_401(self, monkeypatch):
        monkeypatch.setenv("OPEN_NOTEBOOK_PASSWORD", PASSWORD)
        client = make_client()
        response = client.get("/api/thing", headers={"Authorization": "Bearer nope"})
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid password"

    def test_correct_password_200(self, monkeypatch):
        monkeypatch.setenv("OPEN_NOTEBOOK_PASSWORD", PASSWORD)
        client = make_client()
        response = client.get(
            "/api/thing", headers={"Authorization": f"Bearer {PASSWORD}"}
        )
        assert response.status_code == 200
        assert response.json() == {"ok": True}

    def test_excluded_path_passes_without_auth(self, monkeypatch):
        monkeypatch.setenv("OPEN_NOTEBOOK_PASSWORD", PASSWORD)
        client = make_client()
        assert client.get("/health").status_code == 200

    def test_options_passes_without_auth(self, monkeypatch):
        monkeypatch.setenv("OPEN_NOTEBOOK_PASSWORD", PASSWORD)
        client = make_client()
        response = client.options("/api/thing")
        # Not 401: the preflight reaches the app (which has no OPTIONS route)
        assert response.status_code != 401

    def test_password_from_file(self, monkeypatch, tmp_path):
        secret = tmp_path / "password"
        secret.write_text(PASSWORD + "\n")
        monkeypatch.setenv("OPEN_NOTEBOOK_PASSWORD_FILE", str(secret))
        client = make_client()
        assert client.get("/api/thing").status_code == 401
        assert (
            client.get(
                "/api/thing", headers={"Authorization": f"Bearer {PASSWORD}"}
            ).status_code
            == 200
        )


class TestFailClosed:
    def test_missing_password_file_rejects_everything(self, monkeypatch, tmp_path):
        monkeypatch.setenv("OPEN_NOTEBOOK_PASSWORD_FILE", str(tmp_path / "missing"))
        client = make_client()
        # Even the excluded path and a would-be-correct password are refused.
        assert client.get("/health").status_code == 503
        response = client.get(
            "/api/thing", headers={"Authorization": f"Bearer {PASSWORD}"}
        )
        assert response.status_code == 503
        assert "misconfigured" in response.json()["detail"]

    def test_empty_password_file_rejects_everything(self, monkeypatch, tmp_path):
        secret = tmp_path / "password"
        secret.write_text("")
        monkeypatch.setenv("OPEN_NOTEBOOK_PASSWORD_FILE", str(secret))
        client = make_client()
        assert client.get("/api/thing").status_code == 503


class TestBackoff:
    def test_lockout_after_threshold_failures(self, monkeypatch):
        monkeypatch.setenv("OPEN_NOTEBOOK_PASSWORD", PASSWORD)
        monkeypatch.setattr(auth_module, "BACKOFF_THRESHOLD", 3)
        monkeypatch.setattr(auth_module, "BACKOFF_BASE_SECONDS", 30)
        clock = FakeClock()
        client = make_client(clock=clock)
        bad = {"Authorization": "Bearer wrong"}

        assert client.get("/api/thing", headers=bad).status_code == 401
        assert client.get("/api/thing", headers=bad).status_code == 401
        # Third failure hits the threshold -> locked out
        response = client.get("/api/thing", headers=bad)
        assert response.status_code == 429
        assert response.headers["Retry-After"] == "30"

        # Still locked: even the correct password is refused until the lock expires
        good = {"Authorization": f"Bearer {PASSWORD}"}
        assert client.get("/api/thing", headers=good).status_code == 429

        clock.now += 31
        assert client.get("/api/thing", headers=good).status_code == 200

    def test_backoff_grows_exponentially(self, monkeypatch):
        monkeypatch.setenv("OPEN_NOTEBOOK_PASSWORD", PASSWORD)
        monkeypatch.setattr(auth_module, "BACKOFF_THRESHOLD", 2)
        monkeypatch.setattr(auth_module, "BACKOFF_BASE_SECONDS", 10)
        monkeypatch.setattr(auth_module, "BACKOFF_MAX_SECONDS", 25)
        clock = FakeClock()
        client = make_client(clock=clock)
        bad = {"Authorization": "Bearer wrong"}

        client.get("/api/thing", headers=bad)
        r = client.get("/api/thing", headers=bad)
        assert (r.status_code, r.headers["Retry-After"]) == (429, "10")
        clock.now += 11
        r = client.get("/api/thing", headers=bad)
        assert (r.status_code, r.headers["Retry-After"]) == (429, "20")
        clock.now += 21
        r = client.get("/api/thing", headers=bad)
        # Capped at BACKOFF_MAX_SECONDS
        assert (r.status_code, r.headers["Retry-After"]) == (429, "25")

    def test_success_resets_counter(self, monkeypatch):
        monkeypatch.setenv("OPEN_NOTEBOOK_PASSWORD", PASSWORD)
        monkeypatch.setattr(auth_module, "BACKOFF_THRESHOLD", 3)
        client = make_client(clock=FakeClock())
        bad = {"Authorization": "Bearer wrong"}
        good = {"Authorization": f"Bearer {PASSWORD}"}

        client.get("/api/thing", headers=bad)
        client.get("/api/thing", headers=bad)
        assert client.get("/api/thing", headers=good).status_code == 200
        # Counter cleared: two more failures don't lock
        assert client.get("/api/thing", headers=bad).status_code == 401
        assert client.get("/api/thing", headers=bad).status_code == 401

    def test_window_expiry_resets_counter(self, monkeypatch):
        monkeypatch.setenv("OPEN_NOTEBOOK_PASSWORD", PASSWORD)
        monkeypatch.setattr(auth_module, "BACKOFF_THRESHOLD", 3)
        monkeypatch.setattr(auth_module, "BACKOFF_WINDOW_SECONDS", 100)
        clock = FakeClock()
        client = make_client(clock=clock)
        bad = {"Authorization": "Bearer wrong"}

        client.get("/api/thing", headers=bad)
        client.get("/api/thing", headers=bad)
        clock.now += 101
        assert client.get("/api/thing", headers=bad).status_code == 401

    def test_missing_header_does_not_count(self, monkeypatch):
        monkeypatch.setenv("OPEN_NOTEBOOK_PASSWORD", PASSWORD)
        monkeypatch.setattr(auth_module, "BACKOFF_THRESHOLD", 2)
        client = make_client(clock=FakeClock())
        for _ in range(5):
            assert client.get("/api/thing").status_code == 401

    def test_failures_are_logged_with_client_ip(self, monkeypatch):
        monkeypatch.setenv("OPEN_NOTEBOOK_PASSWORD", PASSWORD)
        client = make_client(clock=FakeClock())
        from loguru import logger

        messages: list[str] = []
        sink_id = logger.add(lambda m: messages.append(str(m)), level="WARNING")
        try:
            client.get("/api/thing", headers={"Authorization": "Bearer wrong"})
        finally:
            logger.remove(sink_id)
        assert any("Authentication failed for client testclient" in m for m in messages)


class TestApiDocsGating:
    def test_docs_kwargs(self):
        from api.main import _api_docs_kwargs

        assert _api_docs_kwargs(True) == {
            "docs_url": None,
            "redoc_url": None,
            "openapi_url": None,
        }
        assert _api_docs_kwargs(False)["docs_url"] == "/docs"

    def test_password_auth_enabled_treats_misconfigured_file_as_enabled(
        self, monkeypatch, tmp_path
    ):
        from api.main import _password_auth_enabled

        assert _password_auth_enabled() is False
        monkeypatch.setenv("OPEN_NOTEBOOK_PASSWORD", PASSWORD)
        assert _password_auth_enabled() is True
        monkeypatch.delenv("OPEN_NOTEBOOK_PASSWORD")
        monkeypatch.setenv("OPEN_NOTEBOOK_PASSWORD_FILE", str(tmp_path / "missing"))
        assert _password_auth_enabled() is True

    def test_docs_disabled_when_password_set(self, monkeypatch):
        import api.main as main_module

        monkeypatch.setenv("OPEN_NOTEBOOK_PASSWORD", PASSWORD)
        try:
            reloaded = importlib.reload(main_module)
            assert reloaded.PASSWORD_AUTH_ENABLED is True
            assert reloaded.app.openapi_url is None
            assert reloaded.app.docs_url is None
            assert reloaded.app.redoc_url is None
            client = TestClient(reloaded.app)
            assert client.get("/openapi.json").status_code == 404
            assert client.get("/docs").status_code == 404
            assert client.get("/redoc").status_code == 404
            # Auth itself is on
            assert client.get("/api/notebooks").status_code == 401
        finally:
            # Restore the auth-disabled module state the other API tests expect
            monkeypatch.setenv("OPEN_NOTEBOOK_PASSWORD", "")
            reloaded = importlib.reload(main_module)
            assert reloaded.PASSWORD_AUTH_ENABLED is False

    def test_docs_available_when_auth_disabled(self):
        from api.main import app

        client = TestClient(app)
        assert client.get("/openapi.json").status_code == 200
