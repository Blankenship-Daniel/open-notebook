"""Startup migration: legacy SHA-256 credential tokens are re-encrypted to v2."""

from unittest.mock import AsyncMock, patch

import pytest
from cryptography.fernet import Fernet

from api.credentials_service import upgrade_legacy_credential_tokens
from open_notebook.utils import encryption as enc


def _legacy(passphrase: str, secret: str) -> str:
    return (
        Fernet(enc._derive_fernet_key_legacy(passphrase))
        .encrypt(secret.encode())
        .decode()
    )


@pytest.mark.asyncio
async def test_legacy_rows_are_reencrypted(monkeypatch):
    monkeypatch.setenv("OPEN_NOTEBOOK_ENCRYPTION_KEY", "passphrase")
    enc._reset_cache()
    rows = [
        {"id": "credential:a", "api_key": _legacy("passphrase", "sk-a")},
        {"id": "credential:b", "api_key": enc.encrypt_value("sk-b")},
        {"id": "credential:c", "api_key": None},
    ]
    calls = []

    async def fake_query(q, params=None):
        if q.startswith("SELECT"):
            return rows
        calls.append(params)
        return []

    with patch(
        "open_notebook.database.repository.repo_query",
        new=AsyncMock(side_effect=fake_query),
    ):
        upgraded = await upgrade_legacy_credential_tokens()

    assert upgraded == 1
    assert len(calls) == 1
    assert str(calls[0]["id"]).endswith("a")
    assert calls[0]["api_key"].startswith(enc.TOKEN_VERSION_PREFIX)
    assert enc.decrypt_value(calls[0]["api_key"]) == "sk-a"


@pytest.mark.asyncio
async def test_wrong_key_rows_are_left_alone(monkeypatch):
    monkeypatch.setenv("OPEN_NOTEBOOK_ENCRYPTION_KEY", "passphrase")
    enc._reset_cache()
    rows = [{"id": "credential:x", "api_key": _legacy("other-passphrase", "sk-x")}]
    updates = []

    async def fake_query(q, params=None):
        if q.startswith("SELECT"):
            return rows
        updates.append(params)
        return []

    with patch(
        "open_notebook.database.repository.repo_query",
        new=AsyncMock(side_effect=fake_query),
    ):
        upgraded = await upgrade_legacy_credential_tokens()

    assert upgraded == 0
    assert updates == []
