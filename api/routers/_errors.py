"""Shared error helpers for API routers.

Routers must never echo a raw exception into an HTTP response: DB error
strings carry statement fragments and provider responses carry request
bodies. :func:`internal_error` logs the full exception (with traceback) on
the server and returns a 500 whose ``detail`` is the caller-supplied context
plus a capped excerpt of the exception text.
"""

from typing import Optional

from fastapi import HTTPException
from loguru import logger

ERROR_DETAIL_LIMIT = 200


def _truncate_error(
    msg: Optional[str], limit: int = ERROR_DETAIL_LIMIT
) -> Optional[str]:
    """Cap error text surfaced to clients.

    Command/processing failures can carry arbitrary internal exception text;
    return at most ``limit`` characters so a raw traceback message can't leak
    to the API response. ``None`` passes through unchanged.
    """
    if not msg:
        return msg
    return msg if len(msg) <= limit else msg[:limit] + "…"


def internal_error(e: Exception, context: str) -> HTTPException:
    """Build the HTTP 500 for an unexpected exception in a router.

    Logs ``context`` with the full traceback and returns (does not raise) an
    ``HTTPException`` whose detail is ``"{context}: {truncated exception}"``.
    Use as ``raise internal_error(e, "Error fetching notes")``.
    """
    logger.opt(exception=e).error(f"{context}: {e}")
    truncated = _truncate_error(str(e)) or type(e).__name__
    return HTTPException(status_code=500, detail=f"{context}: {truncated}")


def provider_error(e: Exception, context: str) -> Exception:
    """Map an exception from an LLM-provider call to a typed domain error.

    For router paths that already know they were talking to a model provider
    (chat, ask, transformation execution): ``classify_error`` turns the raw
    exception into ``AuthenticationError`` / ``RateLimitError`` /
    ``NetworkError`` / ... with a user-facing message, and the global handlers
    map that to the right status code (401/429/502/...). The original
    exception is logged in full. Use as ``raise provider_error(e, "...")``.
    """
    from open_notebook.utils.error_classifier import classify_error

    logger.opt(exception=e).error(f"{context}: {e}")
    exc_class, message = classify_error(e)
    exc = exc_class(f"{context}: {message}")
    exc.__cause__ = e
    return exc
