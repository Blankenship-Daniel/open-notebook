"""
API Key Provider - Database-first with environment fallback.

This module provides a unified interface for retrieving API keys and provider
configuration. It reads from Credential records (individual per-provider
credentials) and falls back to environment variables for backward compatibility.

Secrets are handed to esperanto through its ``config=`` parameter (the same
path a credential linked to a model uses via ``Credential.to_esperanto_config``)
and are **never written to ``os.environ``**: process-global env vars leak the
first credential of a provider into every later call and every subprocess.
Code paths that genuinely only read env vars (model discovery) can use
``provider_env_scope`` which exports the values for the duration of a block
and restores the previous environment afterwards.

``provision_provider_keys`` is the one exception: it still exports a
credential into ``os.environ`` (without restoring it) for callers that hand
off to libraries with no ``config=`` path - today only content-core's
speech-to-text in ``open_notebook/graphs/source.py``. Do not use it for
model provisioning.

Usage:
    from open_notebook.ai.key_provider import get_provider_config

    config = await get_provider_config("openai")
    model = AIFactory.create_language("gpt-4", provider="openai", config=config)
"""

import os
from contextlib import asynccontextmanager
from typing import AsyncIterator, Dict, Optional

from loguru import logger

from open_notebook.ai.provider_registry import PROVIDERS
from open_notebook.domain.credential import Credential, apply_azure_api_version_env

# =============================================================================
# Provider Configuration Mapping
# =============================================================================
# Maps provider names to their environment variable names.
# This is the single source of truth for provider-to-env-var mapping.

PROVIDER_CONFIG = {
    # Simple providers (just API key)
    "openai": {
        "env_var": "OPENAI_API_KEY",
    },
    "anthropic": {
        "env_var": "ANTHROPIC_API_KEY",
    },
    "google": {
        "env_var": "GOOGLE_API_KEY",
    },
    "groq": {
        "env_var": "GROQ_API_KEY",
    },
    "mistral": {
        "env_var": "MISTRAL_API_KEY",
    },
    "deepseek": {
        "env_var": "DEEPSEEK_API_KEY",
    },
    "xai": {
        "env_var": "XAI_API_KEY",
    },
    "openrouter": {
        "env_var": "OPENROUTER_API_KEY",
    },
    "voyage": {
        "env_var": "VOYAGE_API_KEY",
    },
    "elevenlabs": {
        "env_var": "ELEVENLABS_API_KEY",
    },
    "deepgram": {
        "env_var": "DEEPGRAM_API_KEY",
    },
    # URL-based providers
    "ollama": {
        "env_var": "OLLAMA_API_BASE",
    },
    # oMLX: Esperanto built-in profile (OMLX_API_KEY / OMLX_API_BASE).
    # Optional API key; base_url from the credential maps to OMLX_API_BASE in
    # provider_env_scope. No OPENAI_COMPATIBLE_* mirroring.
    "omlx": {
        "env_var": "OMLX_API_KEY",
    },
    "dashscope": {
        "env_var": "DASHSCOPE_API_KEY",
    },
    "minimax": {
        "env_var": "MINIMAX_API_KEY",
    },
    "novita": {
        "env_var": "NOVITA_API_KEY",
    },
    "siliconflow": {
        "env_var": "SILICONFLOW_API_KEY",
    },
    "zai": {
        "env_var": "ZAI_API_KEY",
    },
    "ppq": {
        "env_var": "PPQ_API_KEY",
    },
    "cohere": {
        "env_var": "COHERE_API_KEY",
    },
}


def _normalize_provider(provider: str) -> str:
    provider_lower = provider.lower()
    if provider_lower == "openai-compatible":
        return "openai_compatible"
    if provider_lower == "anthropic-compatible":
        return "anthropic_compatible"
    return provider_lower


async def _get_credential(
    provider: str, credential_id: Optional[str] = None
) -> Optional[Credential]:
    """
    Load the credential to use for ``provider``.

    When ``credential_id`` is given (the credential a model is linked to) that
    exact record is loaded and must belong to ``provider``. Otherwise the
    oldest credential for the provider is used - the historical default, only
    appropriate when nothing more specific is known.
    """
    provider = _normalize_provider(provider)
    try:
        if credential_id:
            cred = await Credential.get(credential_id)
            if _normalize_provider(cred.provider) != provider:
                logger.warning(
                    f"Credential {credential_id} belongs to provider "
                    f"'{cred.provider}', not '{provider}'; ignoring it."
                )
                return None
            return cred
    except Exception as e:
        logger.debug(f"Could not load credential from database for {provider}: {e}")
        return None
    return await _get_default_credential(provider)


async def _get_default_credential(provider: str) -> Optional[Credential]:
    """Get the first (oldest) credential for a provider from the database."""
    try:
        credentials = await Credential.get_by_provider(provider)
        if credentials:
            if len(credentials) > 1:
                logger.debug(
                    f"{len(credentials)} credentials stored for {provider}; using the "
                    f"oldest ('{credentials[0].name}'). Link models to a credential "
                    "to pick a specific one."
                )
            return credentials[0]
    except Exception as e:
        logger.debug(f"Could not load credential from database for {provider}: {e}")
    return None


async def get_api_key(provider: str) -> Optional[str]:
    """
    Get API key for a provider. Checks database first, then env var.

    Args:
        provider: Provider name (openai, anthropic, etc.)

    Returns:
        API key string or None if not configured
    """
    cred = await _get_credential(provider)
    if cred and cred.api_key:
        logger.debug(f"Using {provider} API key from Credential")
        return cred.api_key.get_secret_value()

    # Fall back to environment variable
    config_info = PROVIDER_CONFIG.get(provider.lower())
    if config_info:
        env_value = os.environ.get(config_info["env_var"])
        if env_value:
            logger.debug(f"Using {provider} API key from environment variable")
        return env_value

    return None


async def get_provider_config(
    provider: str, credential_id: Optional[str] = None
) -> Dict[str, object]:
    """
    Build the esperanto ``config`` dict for ``provider`` from the database.

    Returns ``Credential.to_esperanto_config()`` of the selected credential
    (see ``_get_credential``), or an empty dict when the database has no
    credential for the provider - in which case esperanto reads the
    operator's own environment variables natively.

    Nothing is written to ``os.environ``.
    """
    cred = await _get_credential(provider, credential_id)
    if not cred:
        return {}
    config = cred.to_esperanto_config()
    if config:
        logger.debug(f"Using credential '{cred.name}' for provider {provider}")
    return config


# =============================================================================
# Scoped env export (for env-only code paths such as model discovery)
# =============================================================================


def credential_env_vars(cred: Credential) -> Dict[str, str]:
    """Map a credential onto the env vars esperanto / discovery read for it."""
    provider = _normalize_provider(cred.provider)
    env: Dict[str, str] = {}
    api_key = cred.api_key.get_secret_value() if cred.api_key else None

    if provider == "vertex":
        if cred.project:
            env["VERTEX_PROJECT"] = cred.project
        if cred.location:
            env["VERTEX_LOCATION"] = cred.location
        if cred.credentials_path:
            env["GOOGLE_APPLICATION_CREDENTIALS"] = cred.credentials_path
        return env

    if provider == "azure":
        if api_key:
            env["AZURE_OPENAI_API_KEY"] = api_key
        if cred.api_version:
            env["AZURE_OPENAI_API_VERSION"] = cred.api_version
        # For Azure, base_url from the UI form maps to endpoint
        azure_endpoint = cred.endpoint or cred.base_url
        if azure_endpoint:
            env["AZURE_OPENAI_ENDPOINT"] = azure_endpoint
        if cred.endpoint_llm:
            env["AZURE_OPENAI_ENDPOINT_LLM"] = cred.endpoint_llm
        if cred.endpoint_embedding:
            env["AZURE_OPENAI_ENDPOINT_EMBEDDING"] = cred.endpoint_embedding
        if cred.endpoint_stt:
            env["AZURE_OPENAI_ENDPOINT_STT"] = cred.endpoint_stt
        if cred.endpoint_tts:
            env["AZURE_OPENAI_ENDPOINT_TTS"] = cred.endpoint_tts
        return env

    if provider in ("openai_compatible", "anthropic_compatible"):
        prefix = provider.upper()
        if api_key:
            env[f"{prefix}_API_KEY"] = api_key
        if cred.base_url:
            env[f"{prefix}_BASE_URL"] = cred.base_url
        return env

    config_info = PROVIDER_CONFIG.get(provider)
    if not config_info:
        return env
    if api_key:
        env[config_info["env_var"]] = api_key
    if cred.base_url:
        env[f"{provider.upper()}_API_BASE"] = cred.base_url
        # Providers with a registry-declared endpoint override (ADR-012) read
        # it under that name (esperanto's profiles and env discovery).
        spec = PROVIDERS.get(provider)
        if spec and spec.base_url_env:
            env[spec.base_url_env] = cred.base_url
    return env


@asynccontextmanager
async def provider_env_scope(
    provider: str,
    credential_id: Optional[str] = None,
    credential: Optional[Credential] = None,
) -> AsyncIterator[Dict[str, str]]:
    """
    Temporarily export the provider's stored credential as environment
    variables, restoring the previous environment on exit.

    Only for code that cannot take a ``config=`` dict (e.g. model discovery
    helpers that read ``os.environ`` directly). The scope is process-wide
    while active, so keep the block short and do not hold it across
    unrelated awaits.
    """
    cred = credential or await _get_credential(provider, credential_id)
    exported = credential_env_vars(cred) if cred else {}
    previous: Dict[str, Optional[str]] = {
        name: os.environ.get(name) for name in exported
    }
    for name, value in exported.items():
        os.environ[name] = value
    try:
        yield exported
    finally:
        for name, old in previous.items():
            if old is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = old


# =============================================================================
# Unscoped env export (upstream behaviour; env-only libraries such as
# content-core). Prefer get_provider_config / provider_env_scope.
# =============================================================================


async def _provision_simple_provider(
    provider: str, credential: Optional[Credential] = None
) -> bool:
    """
    Set environment variable for a simple provider from DB config.

    Returns:
        True if key was set from database, False otherwise
    """
    provider_lower = provider.lower()
    config_info = PROVIDER_CONFIG.get(provider_lower)
    if not config_info:
        return False

    env_var = config_info["env_var"]

    cred = credential or await _get_default_credential(provider_lower)
    if not cred:
        return False

    # Set API key / primary env var
    if cred.api_key:
        os.environ[env_var] = cred.api_key.get_secret_value()
        logger.debug(f"Set {env_var} from Credential")

    # Set base URL if present
    if cred.base_url:
        provider_upper = provider_lower.upper()
        os.environ[f"{provider_upper}_API_BASE"] = cred.base_url
        logger.debug(f"Set {provider_upper}_API_BASE from Credential")
        # Providers with a registry-declared endpoint override (ADR-012) read
        # it under that name (esperanto's profiles and env discovery).
        spec = PROVIDERS.get(provider_lower)
        if spec and spec.base_url_env:
            os.environ[spec.base_url_env] = cred.base_url
            logger.debug(f"Set {spec.base_url_env} from Credential")

    return True


async def _provision_vertex(credential: Optional[Credential] = None) -> bool:
    """
    Set environment variables for Google Vertex AI from DB config.

    Returns:
        True if any keys were set from database
    """
    any_set = False

    cred = credential or await _get_default_credential("vertex")
    if not cred:
        return False

    if cred.project:
        os.environ["VERTEX_PROJECT"] = cred.project
        logger.debug("Set VERTEX_PROJECT from Credential")
        any_set = True
    if cred.location:
        os.environ["VERTEX_LOCATION"] = cred.location
        logger.debug("Set VERTEX_LOCATION from Credential")
        any_set = True
    if cred.credentials_path:
        os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = cred.credentials_path
        logger.debug("Set GOOGLE_APPLICATION_CREDENTIALS from Credential")
        any_set = True

    return any_set


async def _provision_azure(credential: Optional[Credential] = None) -> bool:
    """
    Set environment variables for Azure OpenAI from DB config.

    Returns:
        True if any keys were set from database
    """
    any_set = False

    cred = credential or await _get_default_credential("azure")
    if not cred:
        return False

    if cred.api_key:
        os.environ["AZURE_OPENAI_API_KEY"] = cred.api_key.get_secret_value()
        logger.debug("Set AZURE_OPENAI_API_KEY from Credential")
        any_set = True
    apply_azure_api_version_env(cred.api_version)
    if cred.api_version:
        logger.debug("Set AZURE_OPENAI_API_VERSION from Credential")
        any_set = True
    # For Azure, base_url from the UI form maps to endpoint
    azure_endpoint = cred.endpoint or cred.base_url
    if azure_endpoint:
        os.environ["AZURE_OPENAI_ENDPOINT"] = azure_endpoint
        logger.debug("Set AZURE_OPENAI_ENDPOINT from Credential")
        any_set = True
    if cred.endpoint_llm:
        os.environ["AZURE_OPENAI_ENDPOINT_LLM"] = cred.endpoint_llm
        logger.debug("Set AZURE_OPENAI_ENDPOINT_LLM from Credential")
        any_set = True
    if cred.endpoint_embedding:
        os.environ["AZURE_OPENAI_ENDPOINT_EMBEDDING"] = cred.endpoint_embedding
        logger.debug("Set AZURE_OPENAI_ENDPOINT_EMBEDDING from Credential")
        any_set = True
    if cred.endpoint_stt:
        os.environ["AZURE_OPENAI_ENDPOINT_STT"] = cred.endpoint_stt
        logger.debug("Set AZURE_OPENAI_ENDPOINT_STT from Credential")
        any_set = True
    if cred.endpoint_tts:
        os.environ["AZURE_OPENAI_ENDPOINT_TTS"] = cred.endpoint_tts
        logger.debug("Set AZURE_OPENAI_ENDPOINT_TTS from Credential")
        any_set = True

    return any_set


async def _provision_url_key_compatible(
    provider: str, env_prefix: str, credential: Optional[Credential] = None
) -> bool:
    """Set environment variables for base_url + api_key compatible providers
    (openai_compatible, anthropic_compatible) from DB config.

    Returns:
        True if any keys were set from database
    """
    any_set = False

    cred = credential or await _get_default_credential(provider)
    if not cred:
        return False

    if cred.api_key:
        os.environ[f"{env_prefix}_API_KEY"] = cred.api_key.get_secret_value()
        logger.debug(f"Set {env_prefix}_API_KEY from Credential")
        any_set = True
    if cred.base_url:
        os.environ[f"{env_prefix}_BASE_URL"] = cred.base_url
        logger.debug(f"Set {env_prefix}_BASE_URL from Credential")
        any_set = True

    return any_set


async def _provision_openai_compatible(
    credential: Optional[Credential] = None,
) -> bool:
    """Set environment variables for OpenAI-Compatible providers from DB config."""
    return await _provision_url_key_compatible(
        "openai_compatible", "OPENAI_COMPATIBLE", credential
    )


async def _provision_anthropic_compatible(
    credential: Optional[Credential] = None,
) -> bool:
    """Set environment variables for Anthropic-compatible providers from DB config."""
    return await _provision_url_key_compatible(
        "anthropic_compatible", "ANTHROPIC_COMPATIBLE", credential
    )


async def provision_provider_keys(
    provider: str, credential: Optional[Credential] = None
) -> bool:
    """
    Provision environment variables from database for a specific provider.

    This function checks if the provider has a Credential record stored in the
    database and sets the corresponding environment variables. If the database
    doesn't have the configuration, existing environment variables remain unchanged.

    This is the main entry point for the DB->Env fallback mechanism.

    Args:
        provider: Provider name (openai, anthropic, azure, vertex,
                  openai-compatible, etc.)
        credential: A specific Credential to provision (e.g. the one linked
                  to a model). Defaults to the provider's first credential.

    Returns:
        True if any keys were set from database, False otherwise

    Example:
        # Before provisioning a model, ensure DB keys are in env vars
        await provision_provider_keys("openai")
        model = AIFactory.create_language(model_name="gpt-4", provider="openai")
    """
    # Normalize provider name
    provider_lower = provider.lower()

    # Handle complex providers with multiple config fields
    if provider_lower == "vertex":
        return await _provision_vertex(credential)
    elif provider_lower == "azure":
        return await _provision_azure(credential)
    elif provider_lower in ("openai-compatible", "openai_compatible"):
        return await _provision_openai_compatible(credential)
    elif provider_lower in ("anthropic-compatible", "anthropic_compatible"):
        return await _provision_anthropic_compatible(credential)

    # Handle simple providers
    return await _provision_simple_provider(provider_lower, credential)


async def provision_all_keys() -> dict[str, bool]:
    """
    Provision environment variables from database for all providers.

    NOTE: This function is deprecated for request-time use because it can leave
    stale env vars after key deletion. Keys should only be provisioned at startup
    or via provision_provider_keys() for specific providers.

    Useful at application startup to load all DB-stored keys into environment.

    Returns:
        Dict mapping provider names to whether keys were set from DB
    """
    results: dict[str, bool] = {}

    # Simple providers
    for provider in PROVIDER_CONFIG.keys():
        results[provider] = await provision_provider_keys(provider)

    # Complex providers
    results["vertex"] = await provision_provider_keys("vertex")
    results["azure"] = await provision_provider_keys("azure")
    results["openai_compatible"] = await provision_provider_keys("openai_compatible")
    results["anthropic_compatible"] = await provision_provider_keys(
        "anthropic_compatible"
    )

    return results
