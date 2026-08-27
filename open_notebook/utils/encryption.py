"""
Field-level encryption for sensitive data using API keys.

This module provides encryption/decryption for API keys stored in the database.
Fernet uses AES-128-CBC with HMAC-SHA256 for authenticated encryption.

OPEN_NOTEBOOK_ENCRYPTION_KEY accepts **any string**. The Fernet key is derived
from it with scrypt (a memory-hard KDF) and a fixed application salt, so a
passphrase like ``OPEN_NOTEBOOK_ENCRYPTION_KEY=my-secret`` works, and an
offline brute-force against a leaked database snapshot costs orders of
magnitude more per guess than a plain hash would.

Token format
------------
* ``v2:<fernet token>`` - current format (scrypt-derived key).
* ``<fernet token>`` (no prefix) - legacy format written by older releases,
  where the key was an unsalted ``sha256(passphrase)``. Still decryptable so
  existing rows keep working; re-saving a credential upgrades it to ``v2``.
* Anything that does not look like a Fernet token is treated as legacy
  plaintext and returned as-is.

Usage:
    # Encrypt before storing
    encrypted = encrypt_value(api_key)

    # Decrypt when reading
    decrypted = decrypt_value(encrypted)
"""

import base64
import hashlib
import os
from pathlib import Path
from typing import Dict, Optional

from cryptography.fernet import Fernet, InvalidToken
from loguru import logger

from open_notebook.exceptions import ConfigurationError

# Version prefix for tokens encrypted with the scrypt-derived key.
TOKEN_VERSION_PREFIX = "v2:"

# Fixed application salt for the scrypt derivation. A per-installation random
# salt would have to be stored next to the ciphertext (and migrated); a fixed
# salt still defeats generic rainbow tables and, combined with scrypt's cost
# parameters, makes per-guess brute force expensive. Changing this constant
# would make every v2 token undecryptable - never edit it.
_APP_SALT = b"open-notebook/credential-encryption/v2"
_SCRYPT_N = 2**15
_SCRYPT_R = 8
_SCRYPT_P = 1
# scrypt needs 128 * r * N bytes (32 MiB for the parameters above); Python's
# default maxmem is exactly 32 MiB, which the implementation's overhead pushes
# over the limit. Give it headroom.
_SCRYPT_MAXMEM = 128 * _SCRYPT_R * _SCRYPT_N * 2


def get_secret_from_env(var_name: str) -> Optional[str]:
    """
    Get a secret from environment, supporting Docker secrets pattern.

    Checks for VAR_FILE first (Docker secrets), then falls back to VAR.

    Args:
        var_name: Base name of the environment variable (e.g., "OPEN_NOTEBOOK_ENCRYPTION_KEY")

    Returns:
        The secret value, or None if not configured.

    Raises:
        ConfigurationError: If ``{var_name}_FILE`` is set but the file is
            missing, unreadable or empty. A Docker-secrets deployment that
            loses its secret mount must fail loudly rather than silently run
            with the secret unset (which, for the password, would mean no
            authentication at all).
    """
    file_var = f"{var_name}_FILE"
    file_path = os.environ.get(file_var)
    if file_path:
        path = Path(file_path)
        try:
            if not path.is_file():
                raise ConfigurationError(
                    f"{file_var} is set but no file exists at {file_path}. "
                    f"Mount the secret or unset {file_var}."
                )
            secret = path.read_text().strip()
        except ConfigurationError:
            raise
        except Exception as e:
            raise ConfigurationError(
                f"{file_var} is set but {file_path} could not be read: {e}"
            ) from e
        if not secret:
            raise ConfigurationError(
                f"{file_var} points to an empty file: {file_path}. "
                f"Write the secret to it or unset {file_var}."
            )
        logger.debug(f"Loaded {var_name} from file: {file_path}")
        return secret

    # Fall back to direct environment variable
    return os.environ.get(var_name)


def _get_or_create_encryption_key() -> str:
    """
    Get encryption key from environment, requires explicit configuration.

    Priority:
    1. OPEN_NOTEBOOK_ENCRYPTION_KEY_FILE (Docker secrets)
    2. OPEN_NOTEBOOK_ENCRYPTION_KEY (environment variable)

    For production deployments, you MUST set OPEN_NOTEBOOK_ENCRYPTION_KEY explicitly!

    Returns:
        Encryption key string.

    Raises:
        ValueError: If no encryption key is configured.
    """
    # First check environment/Docker secrets
    key = get_secret_from_env("OPEN_NOTEBOOK_ENCRYPTION_KEY")
    if key:
        return key

    raise ValueError(
        "OPEN_NOTEBOOK_ENCRYPTION_KEY is not set. "
        "Set this environment variable to any secret string to enable "
        "encrypted storage of API keys in the database."
    )


# Lazy-loaded encryption key: initialized on first use, not at import time.
# This prevents the entire app from crashing if the key is not yet configured
# when other modules import from this file.
_ENCRYPTION_KEY: Optional[str] = None

# Derived Fernet keys, cached per passphrase. scrypt with the parameters above
# costs tens of milliseconds and ~32 MiB per call; credentials are decrypted
# on every model provisioning, so derive once per process.
_DERIVED_KEY_CACHE: Dict[tuple[str, str], bytes] = {}

# Emit the "legacy token decrypted" advice once per process, not per row.
_LEGACY_WARNING_EMITTED = False


def _reset_cache() -> None:
    """Forget the cached passphrase and derived keys (used by tests)."""
    global _ENCRYPTION_KEY, _LEGACY_WARNING_EMITTED
    _ENCRYPTION_KEY = None
    _LEGACY_WARNING_EMITTED = False
    _DERIVED_KEY_CACHE.clear()


def _get_encryption_key() -> str:
    """Get the encryption key, initializing lazily on first call."""
    global _ENCRYPTION_KEY
    if _ENCRYPTION_KEY is None:
        _ENCRYPTION_KEY = _get_or_create_encryption_key()
    return _ENCRYPTION_KEY


def _derive_fernet_key_v2(passphrase: str) -> bytes:
    """Derive the current (v2) Fernet key: scrypt + fixed application salt."""
    cache_key = ("v2", passphrase)
    derived = _DERIVED_KEY_CACHE.get(cache_key)
    if derived is None:
        raw = hashlib.scrypt(
            passphrase.encode("utf-8"),
            salt=_APP_SALT,
            n=_SCRYPT_N,
            r=_SCRYPT_R,
            p=_SCRYPT_P,
            dklen=32,
            maxmem=_SCRYPT_MAXMEM,
        )
        derived = base64.urlsafe_b64encode(raw)
        _DERIVED_KEY_CACHE[cache_key] = derived
    return derived


def _derive_fernet_key_legacy(passphrase: str) -> bytes:
    """Derive the legacy (pre-v2) Fernet key: unsalted SHA-256 of the passphrase.

    Kept only so tokens written by earlier releases keep decrypting. Never
    used for new tokens.
    """
    cache_key = ("legacy", passphrase)
    derived = _DERIVED_KEY_CACHE.get(cache_key)
    if derived is None:
        derived = base64.urlsafe_b64encode(
            hashlib.sha256(passphrase.encode("utf-8")).digest()
        )
        _DERIVED_KEY_CACHE[cache_key] = derived
    return derived


def _ensure_fernet_key(key: str) -> str:
    """Derive a valid Fernet key (current v2 scheme) from an arbitrary string."""
    return _derive_fernet_key_v2(key).decode()


def get_fernet() -> Fernet:
    """
    Get Fernet instance with the configured encryption key (v2 derivation).

    Returns:
        Fernet instance.

    Raises:
        ValueError: If encryption key is not configured.
    """
    return Fernet(_derive_fernet_key_v2(_get_encryption_key()))


def _get_legacy_fernet() -> Fernet:
    return Fernet(_derive_fernet_key_legacy(_get_encryption_key()))


def encrypt_value(value: str) -> str:
    """
    Encrypt a string value using Fernet symmetric encryption.

    Args:
        value: The plain text string to encrypt.

    Returns:
        Versioned, base64-encoded encrypted string (``v2:...``).

    Raises:
        ValueError: If encryption is not configured.
    """
    fernet = get_fernet()
    return TOKEN_VERSION_PREFIX + fernet.encrypt(value.encode()).decode()


def looks_like_fernet_token(s: str) -> bool:
    """
    Check if string looks like a Fernet encrypted token.

    Accepts both the versioned (``v2:``) and the legacy un-prefixed form.

    Fernet tokens are versioned (1 byte) + timestamp (8 bytes) + IV (16 bytes)
    + ciphertext (variable, multiple of 16 with PKCS7 padding) + HMAC (32 bytes).
    Minimum decoded size is 73 bytes (1+8+16+16+32) for the smallest payload.
    """
    if s.startswith(TOKEN_VERSION_PREFIX):
        s = s[len(TOKEN_VERSION_PREFIX) :]
    if len(s) < 100:  # Base64 of 73 bytes = ~100 chars minimum
        return False
    try:
        decoded = base64.urlsafe_b64decode(s)
        # Fernet: version(1) + timestamp(8) + IV(16) + ciphertext(>=16) + HMAC(32)
        # Minimum 73 bytes, ciphertext must be multiple of 16 (AES block size)
        if len(decoded) < 73:
            return False
        ciphertext_len = len(decoded) - 1 - 8 - 16 - 32
        return ciphertext_len > 0 and ciphertext_len % 16 == 0
    except Exception:
        return False


def is_legacy_token(value: Optional[str]) -> bool:
    """
    True when ``value`` is a Fernet token written by an earlier release
    (un-prefixed, unsalted-SHA-256 key derivation) that should be re-encrypted
    into the current ``v2:`` format. Plaintext and ``v2:`` values return False.
    """
    if not value or value.startswith(TOKEN_VERSION_PREFIX):
        return False
    return looks_like_fernet_token(value)


def _warn_legacy_token_once() -> None:
    global _LEGACY_WARNING_EMITTED
    if _LEGACY_WARNING_EMITTED:
        return
    _LEGACY_WARNING_EMITTED = True
    logger.warning(
        "Decrypted a credential stored with the legacy (unsalted SHA-256) key "
        "derivation. It still works, but re-save the credential in Settings → "
        "Credentials to upgrade it to the stronger scrypt-based format."
    )


def decrypt_value(value: str) -> str:
    """
    Decrypt a Fernet-encrypted string value.

    Order of attempts:
    1. ``v2:`` tokens - current scrypt-derived key only.
    2. Un-prefixed values that look like a Fernet token - the current key
       first, then the legacy unsalted-SHA-256 key (rows written by earlier
       releases; logs a one-time warning suggesting a re-save).
    3. Anything else - returned unchanged (legacy plaintext rows).

    Args:
        value: The encrypted string (or plain text for legacy data).

    Returns:
        Decrypted plain text string, or original value if not encrypted.

    Raises:
        ValueError: If encryption is not configured or if decryption fails
            for what appears to be encrypted data (wrong key).
    """
    wrong_key_error = ValueError(
        "Decryption failed: data appears to be encrypted but key is incorrect. "
        "Check OPEN_NOTEBOOK_ENCRYPTION_KEY configuration."
    )

    if value.startswith(TOKEN_VERSION_PREFIX):
        token = value[len(TOKEN_VERSION_PREFIX) :].encode()
        try:
            return get_fernet().decrypt(token).decode()
        except InvalidToken:
            raise wrong_key_error from None
        except ValueError:
            raise
        except Exception as e:
            logger.error(f"Decryption failed: {e}")
            raise ValueError(f"Decryption failed: {str(e)}") from e

    token = value.encode()
    try:
        return get_fernet().decrypt(token).decode()
    except InvalidToken:
        pass
    except ValueError:
        raise
    except Exception as e:
        logger.error(f"Decryption failed: {e}")
        raise ValueError(f"Decryption failed: {str(e)}") from e

    if not looks_like_fernet_token(value):
        # Not a valid token - treat as legacy plaintext
        return value

    try:
        decrypted = _get_legacy_fernet().decrypt(token).decode()
    except InvalidToken:
        # Looks like encrypted data but failed with both keys - wrong key
        raise wrong_key_error from None
    _warn_legacy_token_once()
    return decrypted
