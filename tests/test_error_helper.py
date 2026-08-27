"""
ON-21: routers must not echo raw exception text into 500 bodies. The shared
helpers in api/routers/_errors.py log the full exception server-side and
return a capped, context-prefixed detail.
"""

import logging

from fastapi import HTTPException

from api.routers._errors import (
    ERROR_DETAIL_LIMIT,
    _truncate_error,
    internal_error,
    provider_error,
)
from open_notebook.exceptions import (
    AuthenticationError,
    ExternalServiceError,
    RateLimitError,
)


class TestTruncateError:
    def test_none_and_empty_pass_through(self):
        assert _truncate_error(None) is None
        assert _truncate_error("") == ""

    def test_short_message_is_unchanged(self):
        assert _truncate_error("short") == "short"

    def test_long_message_is_capped(self):
        msg = "x" * (ERROR_DETAIL_LIMIT + 50)
        out = _truncate_error(msg)
        assert out is not None
        assert len(out) == ERROR_DETAIL_LIMIT + 1
        assert out.endswith("…")


class TestInternalError:
    def test_returns_500_with_context_and_truncated_detail(self):
        exc = internal_error(RuntimeError("boom"), "Error fetching notes")
        assert isinstance(exc, HTTPException)
        assert exc.status_code == 500
        assert exc.detail == "Error fetching notes: boom"

    def test_long_exception_text_is_capped(self):
        secret = "SELECT * FROM credential WHERE api_key = " + "k" * 500
        exc = internal_error(RuntimeError(secret), "Error")
        assert secret not in exc.detail
        assert len(exc.detail) <= len("Error: ") + ERROR_DETAIL_LIMIT + 1

    def test_empty_exception_text_falls_back_to_type_name(self):
        exc = internal_error(KeyError(), "Error")
        assert exc.detail == "Error: KeyError"

    def test_logs_full_exception_with_traceback(self, caplog):
        from loguru import logger

        handler_id = logger.add(caplog.handler, level="DEBUG", format="{message}")
        try:
            try:
                raise RuntimeError("full internal detail " + "y" * 400)
            except RuntimeError as e:
                internal_error(e, "ctx")
        finally:
            logger.remove(handler_id)
        record = next(r for r in caplog.records if "ctx" in r.getMessage())
        assert record.levelno == logging.ERROR
        assert "full internal detail" in record.getMessage()
        assert record.exc_info is not None  # traceback attached


class TestProviderError:
    def test_maps_auth_failure_to_authentication_error(self):
        exc = provider_error(Exception("401 Unauthorized: invalid api key"), "Chat")
        assert isinstance(exc, AuthenticationError)
        assert "API key" in str(exc)
        assert str(exc).startswith("Chat: ")

    def test_maps_rate_limit(self):
        exc = provider_error(Exception("429 too many requests"), "Ask")
        assert isinstance(exc, RateLimitError)

    def test_unclassified_is_external_service_error_with_capped_text(self):
        raw = Exception("weird provider payload " + "z" * 500)
        exc = provider_error(raw, "Ask")
        assert isinstance(exc, ExternalServiceError)
        assert "z" * 500 not in str(exc)
        assert exc.__cause__ is raw
