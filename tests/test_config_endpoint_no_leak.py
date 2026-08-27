"""
Regression test for GET /api/config (api/routers/config.py) - an
unauthenticated endpoint (listed in PasswordAuthMiddleware's
excluded_paths).

An earlier audit flagged check_database_health() as leaking raw exception
text to unauthenticated callers. Reading the current code: the exception
string does get put into check_database_health()'s internal return dict
(`error` key), but get_config() only logs that value server-side
(logger.warning) - it never includes it in the JSON response, which
carries just `dbStatus` ("online"/"offline"). This test locks that
contract in so a future edit can't reintroduce the leak by, e.g., adding
`"error": db_health.get("error")` to the response dict.
"""

from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


SENSITIVE_MESSAGE = "connection refused to internal-db-host.corp.local:8000: password auth failed for user 'root'"


class TestConfigEndpointDoesNotLeakDbErrors:
    def test_db_failure_does_not_include_raw_error_in_response(self, client):
        with patch(
            "api.routers.config.repo_query",
            new=AsyncMock(side_effect=RuntimeError(SENSITIVE_MESSAGE)),
        ):
            response = client.get("/api/config")

        assert response.status_code == 200
        body = response.json()
        assert SENSITIVE_MESSAGE not in response.text
        assert "error" not in body
        assert body["dbStatus"] == "offline"
        assert set(body.keys()) == {"version", "latestVersion", "hasUpdate", "dbStatus"}

    def test_db_timeout_does_not_include_raw_error_in_response(self, client):
        import asyncio

        with patch(
            "api.routers.config.repo_query",
            new=AsyncMock(side_effect=asyncio.TimeoutError()),
        ):
            response = client.get("/api/config")

        assert response.status_code == 200
        body = response.json()
        assert "error" not in body
        assert body["dbStatus"] == "offline"

    def test_healthy_db_reports_online(self, client):
        with patch(
            "api.routers.config.repo_query",
            new=AsyncMock(return_value=[{"result": 1}]),
        ):
            response = client.get("/api/config")

        assert response.status_code == 200
        assert response.json()["dbStatus"] == "online"

    def test_config_endpoint_is_unauthenticated(self, client):
        """Sanity check that this endpoint really is reachable without a
        password - the scenario the finding's "unauthenticated" framing
        depends on."""
        response = client.get("/api/config")
        assert response.status_code != 401


class TestConfigEndpointVersionGating:
    """With a password configured, the version fields are only returned to a
    caller holding the bearer token; dbStatus stays public for the login page."""

    @pytest.fixture
    def db_online(self):
        with patch(
            "api.routers.config.repo_query",
            new=AsyncMock(return_value=[{"result": 1}]),
        ):
            yield

    def test_anonymous_caller_gets_only_db_status(self, client, db_online, monkeypatch):
        monkeypatch.setattr(
            "api.routers.config.get_secret_from_env", lambda _name: "s3cret"
        )
        response = client.get("/api/config")
        assert response.status_code == 200
        assert response.json() == {"dbStatus": "online"}

    def test_wrong_token_gets_only_db_status(self, client, db_online, monkeypatch):
        monkeypatch.setattr(
            "api.routers.config.get_secret_from_env", lambda _name: "s3cret"
        )
        response = client.get("/api/config", headers={"Authorization": "Bearer nope"})
        assert response.status_code == 200
        assert set(response.json().keys()) == {"dbStatus"}

    def test_valid_bearer_gets_version_fields(self, client, db_online, monkeypatch):
        monkeypatch.setattr(
            "api.routers.config.get_secret_from_env", lambda _name: "s3cret"
        )
        with patch(
            "api.routers.config.get_latest_version_cached",
            new=AsyncMock(return_value=("9.9.9", True)),
        ):
            response = client.get(
                "/api/config", headers={"Authorization": "Bearer s3cret"}
            )
        assert response.status_code == 200
        body = response.json()
        assert set(body.keys()) == {"version", "latestVersion", "hasUpdate", "dbStatus"}
        assert body["latestVersion"] == "9.9.9"
        assert body["hasUpdate"] is True

    def test_misconfigured_secret_fails_closed(self, client, db_online, monkeypatch):
        from open_notebook.exceptions import ConfigurationError

        def boom(_name):
            raise ConfigurationError("password file missing")

        monkeypatch.setattr("api.routers.config.get_secret_from_env", boom)
        response = client.get(
            "/api/config", headers={"Authorization": "Bearer anything"}
        )
        assert response.status_code == 200
        assert set(response.json().keys()) == {"dbStatus"}

    def test_update_check_can_be_disabled(self, client, db_online, monkeypatch):
        monkeypatch.setenv("OPEN_NOTEBOOK_CHECK_UPDATES", "false")
        github = AsyncMock(return_value=("9.9.9", True))
        with patch("api.routers.config.get_latest_version_cached", new=github):
            response = client.get("/api/config")
        assert response.status_code == 200
        body = response.json()
        github.assert_not_awaited()
        assert body["latestVersion"] is None
        assert body["hasUpdate"] is False
        assert "version" in body
