import secrets
import time
from typing import Callable, Optional

from fastapi import Request
from loguru import logger
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp

from open_notebook.exceptions import ConfigurationError
from open_notebook.utils.encryption import get_secret_from_env

# Per-client-IP failure throttling. After BACKOFF_THRESHOLD wrong passwords
# within BACKOFF_WINDOW_SECONDS the client is locked out for
# BACKOFF_BASE_SECONDS, doubling on every further failure up to
# BACKOFF_MAX_SECONDS. A correct password clears the counter.
BACKOFF_THRESHOLD = 5
BACKOFF_WINDOW_SECONDS = 10 * 60
BACKOFF_BASE_SECONDS = 30
BACKOFF_MAX_SECONDS = 60 * 60
# Bound the in-memory table: once it grows past this, expired entries are
# pruned before a new client is added.
BACKOFF_TABLE_PRUNE_SIZE = 10_000


class _FailureRecord:
    __slots__ = ("count", "window_start", "locked_until")

    def __init__(self, now: float) -> None:
        self.count = 0
        self.window_start = now
        self.locked_until = 0.0


class PasswordAuthMiddleware(BaseHTTPMiddleware):
    """
    Middleware to check password authentication for all API requests.
    Auth is fully disabled (no hardcoded default password) if
    OPEN_NOTEBOOK_PASSWORD is not set.
    Supports Docker secrets via OPEN_NOTEBOOK_PASSWORD_FILE.

    Fail-closed: if the password cannot be loaded (for example
    OPEN_NOTEBOOK_PASSWORD_FILE points at a missing or empty file) every
    request is rejected with 503 instead of silently running unauthenticated.

    Repeated wrong passwords from one client IP are throttled with an
    exponential backoff (429 + Retry-After); failures are logged at WARNING
    with the client IP so operators can see brute-force attempts.
    """

    def __init__(
        self,
        app: ASGIApp,
        excluded_paths: Optional[list[str]] = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__(app)
        self.password: Optional[str] = None
        self.config_error: Optional[str] = None
        try:
            self.password = get_secret_from_env("OPEN_NOTEBOOK_PASSWORD")
        except ConfigurationError as e:
            # Fail closed: a misconfigured secret must not degrade to "no auth".
            self.config_error = str(e)
            logger.critical(
                f"Password authentication could not be configured; rejecting all "
                f"requests until this is fixed: {e}"
            )
        self.excluded_paths: list[str] = excluded_paths or [
            "/",
            "/health",
            "/docs",
            "/openapi.json",
            "/redoc",
        ]
        self._clock = clock
        self._failures: dict[str, _FailureRecord] = {}

    # ------------------------------------------------------------------
    # Backoff bookkeeping
    # ------------------------------------------------------------------

    @staticmethod
    def _client_ip(request: Request) -> str:
        return request.client.host if request.client else "unknown"

    def _prune_expired(self, now: float) -> None:
        expired = [
            ip
            for ip, rec in self._failures.items()
            if rec.locked_until <= now
            and now - rec.window_start > BACKOFF_WINDOW_SECONDS
        ]
        for ip in expired:
            del self._failures[ip]

    def _retry_after(self, ip: str) -> Optional[int]:
        """Seconds the client must wait, or None if it is not locked out."""
        rec = self._failures.get(ip)
        if rec is None:
            return None
        now = self._clock()
        if rec.locked_until > now:
            return max(1, int(rec.locked_until - now + 0.999))
        return None

    def _record_failure(self, ip: str, reason: str) -> Optional[int]:
        """Record a failed attempt; return a Retry-After if the client is now locked."""
        now = self._clock()
        rec = self._failures.get(ip)
        if rec is None:
            if len(self._failures) >= BACKOFF_TABLE_PRUNE_SIZE:
                self._prune_expired(now)
            rec = _FailureRecord(now)
            self._failures[ip] = rec
        elif (
            now - rec.window_start > BACKOFF_WINDOW_SECONDS and rec.locked_until <= now
        ):
            # Window expired and no active lock: start counting afresh.
            rec.count = 0
            rec.window_start = now

        rec.count += 1
        logger.warning(
            f"Authentication failed for client {ip} ({reason}); "
            f"{rec.count} failure(s) in the current window"
        )

        if rec.count < BACKOFF_THRESHOLD:
            return None

        exponent = rec.count - BACKOFF_THRESHOLD
        delay = min(BACKOFF_BASE_SECONDS * (2**exponent), BACKOFF_MAX_SECONDS)
        rec.locked_until = now + delay
        logger.warning(
            f"Client {ip} locked out for {delay}s after {rec.count} failed "
            f"authentication attempts"
        )
        return int(delay)

    def _record_success(self, ip: str) -> None:
        self._failures.pop(ip, None)

    # ------------------------------------------------------------------
    # Responses
    # ------------------------------------------------------------------

    @staticmethod
    def _unauthorized(detail: str) -> JSONResponse:
        return JSONResponse(
            status_code=401,
            content={"detail": detail},
            headers={"WWW-Authenticate": "Bearer"},
        )

    @staticmethod
    def _too_many_attempts(retry_after: int) -> JSONResponse:
        return JSONResponse(
            status_code=429,
            content={
                "detail": "Too many failed authentication attempts. "
                f"Retry in {retry_after} seconds."
            },
            headers={"Retry-After": str(retry_after)},
        )

    def _failed(self, ip: str, reason: str, detail: str) -> JSONResponse:
        retry_after = self._record_failure(ip, reason)
        if retry_after is not None:
            return self._too_many_attempts(retry_after)
        return self._unauthorized(detail)

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        # Skip authentication for CORS preflight requests (OPTIONS)
        if request.method == "OPTIONS":
            return await call_next(request)

        # Fail closed when the password secret is misconfigured
        if self.config_error is not None:
            return JSONResponse(
                status_code=503,
                content={
                    "detail": "Authentication is misconfigured on the server. "
                    "Check OPEN_NOTEBOOK_PASSWORD_FILE."
                },
            )

        # Skip authentication if no password is set
        if not self.password:
            return await call_next(request)

        # Skip authentication for excluded paths
        if request.url.path in self.excluded_paths:
            return await call_next(request)

        ip = self._client_ip(request)

        # Locked-out clients get a 429 before any credential is examined
        retry_after = self._retry_after(ip)
        if retry_after is not None:
            return self._too_many_attempts(retry_after)

        # Check authorization header
        auth_header = request.headers.get("Authorization")

        if not auth_header:
            # A missing header is a misconfigured client, not a guess: don't
            # count it against the backoff budget.
            return self._unauthorized("Missing authorization header")

        # Expected format: "Bearer {password}"
        try:
            scheme, credentials = auth_header.split(" ", 1)
            if scheme.lower() != "bearer":
                raise ValueError("Invalid authentication scheme")
        except ValueError:
            return self._failed(
                ip,
                "malformed authorization header",
                "Invalid authorization header format",
            )

        # Check password (constant-time to avoid a timing side-channel)
        if not secrets.compare_digest(
            credentials.encode("latin-1"), self.password.encode("utf-8")
        ):
            return self._failed(ip, "invalid password", "Invalid password")

        # Password is correct, proceed with the request
        self._record_success(ip)
        response = await call_next(request)
        return response
