"""
Tests for open_notebook.utils.encryption (ON-03 / ON-05).

Covers the scrypt-derived v2 token format, backwards compatibility with the
legacy unsalted-SHA-256 tokens already stored in live databases, the
plaintext fallback, wrong/missing key behaviour and the fail-closed
``*_FILE`` secret loading.
"""

import base64
import hashlib

import pytest
from cryptography.fernet import Fernet

from open_notebook.exceptions import ConfigurationError
from open_notebook.utils import encryption
from open_notebook.utils.encryption import (
    TOKEN_VERSION_PREFIX,
    decrypt_value,
    encrypt_value,
    get_secret_from_env,
    looks_like_fernet_token,
)

PASSPHRASE = "my-secret-passphrase"


@pytest.fixture(autouse=True)
def _clean_encryption_state(monkeypatch):
    monkeypatch.delenv("OPEN_NOTEBOOK_ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("OPEN_NOTEBOOK_ENCRYPTION_KEY_FILE", raising=False)
    encryption._reset_cache()
    yield
    encryption._reset_cache()


def _set_key(monkeypatch, value: str) -> None:
    monkeypatch.setenv("OPEN_NOTEBOOK_ENCRYPTION_KEY", value)
    encryption._reset_cache()


def _legacy_encrypt(passphrase: str, value: str) -> str:
    """Reproduce what releases before the scrypt derivation wrote to the DB."""
    key = base64.urlsafe_b64encode(hashlib.sha256(passphrase.encode()).digest())
    return Fernet(key).encrypt(value.encode()).decode()


class TestRoundTrip:
    def test_v2_round_trip(self, monkeypatch):
        _set_key(monkeypatch, PASSPHRASE)
        token = encrypt_value("sk-live-1234567890")
        assert token.startswith(TOKEN_VERSION_PREFIX)
        assert decrypt_value(token) == "sk-live-1234567890"

    def test_v2_key_is_not_plain_sha256(self, monkeypatch):
        """The derived key must differ from the legacy unsalted SHA-256 key."""
        legacy = base64.urlsafe_b64encode(hashlib.sha256(PASSPHRASE.encode()).digest())
        assert encryption._derive_fernet_key_v2(PASSPHRASE) != legacy

    def test_v2_derivation_is_deterministic(self):
        assert encryption._derive_fernet_key_v2(PASSPHRASE) == (
            encryption._derive_fernet_key_v2(PASSPHRASE)
        )
        assert encryption._derive_fernet_key_v2(
            "a"
        ) != encryption._derive_fernet_key_v2("b")

    def test_looks_like_token_handles_prefix(self, monkeypatch):
        _set_key(monkeypatch, PASSPHRASE)
        token = encrypt_value("value")
        assert looks_like_fernet_token(token)
        assert looks_like_fernet_token(token[len(TOKEN_VERSION_PREFIX) :])
        assert not looks_like_fernet_token("sk-plaintext")


class TestLegacyCompatibility:
    def test_legacy_token_still_decrypts(self, monkeypatch):
        _set_key(monkeypatch, PASSPHRASE)
        legacy_token = _legacy_encrypt(PASSPHRASE, "sk-old-row")
        assert not legacy_token.startswith(TOKEN_VERSION_PREFIX)
        assert decrypt_value(legacy_token) == "sk-old-row"

    def test_legacy_token_warns_once(self, monkeypatch):
        _set_key(monkeypatch, PASSPHRASE)
        legacy_token = _legacy_encrypt(PASSPHRASE, "sk-old-row")
        messages: list[str] = []
        from loguru import logger

        sink_id = logger.add(lambda m: messages.append(str(m)), level="WARNING")
        try:
            decrypt_value(legacy_token)
            decrypt_value(legacy_token)
        finally:
            logger.remove(sink_id)
        hits = [m for m in messages if "legacy" in m and "re-save" in m]
        assert len(hits) == 1

    def test_legacy_token_with_wrong_key_raises(self, monkeypatch):
        _set_key(monkeypatch, "another-passphrase")
        legacy_token = _legacy_encrypt(PASSPHRASE, "sk-old-row")
        with pytest.raises(ValueError, match="key is incorrect"):
            decrypt_value(legacy_token)

    def test_re_encrypting_upgrades_to_v2(self, monkeypatch):
        _set_key(monkeypatch, PASSPHRASE)
        plain = decrypt_value(_legacy_encrypt(PASSPHRASE, "sk-old-row"))
        upgraded = encrypt_value(plain)
        assert upgraded.startswith(TOKEN_VERSION_PREFIX)
        assert decrypt_value(upgraded) == "sk-old-row"


class TestFailures:
    def test_wrong_key_raises(self, monkeypatch):
        _set_key(monkeypatch, PASSPHRASE)
        token = encrypt_value("sk-secret")
        _set_key(monkeypatch, "not-the-same-key")
        with pytest.raises(ValueError, match="key is incorrect"):
            decrypt_value(token)

    def test_plaintext_fallback(self, monkeypatch):
        _set_key(monkeypatch, PASSPHRASE)
        assert decrypt_value("sk-plaintext-legacy-row") == "sk-plaintext-legacy-row"

    def test_missing_key_raises_on_encrypt(self):
        with pytest.raises(ValueError, match="OPEN_NOTEBOOK_ENCRYPTION_KEY is not set"):
            encrypt_value("anything")

    def test_missing_key_raises_on_decrypt(self):
        with pytest.raises(ValueError, match="OPEN_NOTEBOOK_ENCRYPTION_KEY is not set"):
            decrypt_value("v2:whatever")


class TestGetSecretFromEnv:
    def test_plain_env_var(self, monkeypatch):
        monkeypatch.setenv("MY_SECRET", "value")
        assert get_secret_from_env("MY_SECRET") == "value"

    def test_unset_returns_none(self, monkeypatch):
        monkeypatch.delenv("MY_SECRET", raising=False)
        monkeypatch.delenv("MY_SECRET_FILE", raising=False)
        assert get_secret_from_env("MY_SECRET") is None

    def test_file_takes_precedence(self, monkeypatch, tmp_path):
        secret_file = tmp_path / "secret"
        secret_file.write_text("from-file\n")
        monkeypatch.setenv("MY_SECRET", "from-env")
        monkeypatch.setenv("MY_SECRET_FILE", str(secret_file))
        assert get_secret_from_env("MY_SECRET") == "from-file"

    def test_missing_file_raises_instead_of_falling_back(self, monkeypatch, tmp_path):
        monkeypatch.setenv("MY_SECRET", "from-env")
        monkeypatch.setenv("MY_SECRET_FILE", str(tmp_path / "does-not-exist"))
        with pytest.raises(ConfigurationError, match="no file exists"):
            get_secret_from_env("MY_SECRET")

    def test_empty_file_raises(self, monkeypatch, tmp_path):
        secret_file = tmp_path / "secret"
        secret_file.write_text("   \n")
        monkeypatch.setenv("MY_SECRET_FILE", str(secret_file))
        with pytest.raises(ConfigurationError, match="empty file"):
            get_secret_from_env("MY_SECRET")

    def test_directory_raises(self, monkeypatch, tmp_path):
        monkeypatch.setenv("MY_SECRET_FILE", str(tmp_path))
        with pytest.raises(ConfigurationError):
            get_secret_from_env("MY_SECRET")


class TestIsLegacyToken:
    def test_v2_token_is_not_legacy(self, monkeypatch):
        from open_notebook.utils import encryption as enc

        monkeypatch.setenv("OPEN_NOTEBOOK_ENCRYPTION_KEY", "passphrase")
        enc._reset_cache()
        assert not enc.is_legacy_token(enc.encrypt_value("secret"))

    def test_legacy_token_is_legacy(self, monkeypatch):
        from cryptography.fernet import Fernet

        from open_notebook.utils import encryption as enc

        monkeypatch.setenv("OPEN_NOTEBOOK_ENCRYPTION_KEY", "passphrase")
        enc._reset_cache()
        legacy = (
            Fernet(enc._derive_fernet_key_legacy("passphrase"))
            .encrypt(b"secret")
            .decode()
        )
        assert enc.is_legacy_token(legacy)

    def test_plaintext_and_empty_are_not_legacy(self):
        from open_notebook.utils import encryption as enc

        assert not enc.is_legacy_token("sk-plaintext")
        assert not enc.is_legacy_token("")
        assert not enc.is_legacy_token(None)
