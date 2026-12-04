import asyncio
import os
import re
import threading
import weakref
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import (
    Any,
    AsyncIterator,
    Awaitable,
    Callable,
    Dict,
    List,
    Optional,
    Tuple,
    TypeVar,
    Union,
)

from loguru import logger
from surrealdb import AsyncSurreal, RecordID  # type: ignore
from surrealdb.data.types.table import Table  # type: ignore
from websockets.exceptions import ConnectionClosed, WebSocketException

from open_notebook.exceptions import DatabaseOperationError
from open_notebook.utils.proxy import ensure_internal_no_proxy

# Keep the internal SurrealDB websocket out of any configured HTTP proxy
# (issue #1160). Runs at import time - i.e. before any db_connection() can be
# opened - so it protects every entrypoint (API + worker) that touches the DB.
ensure_internal_no_proxy()

T = TypeVar("T", Dict[str, Any], List[Dict[str, Any]])

# Bare SurrealDB table/relation identifier: no ':', whitespace, or query
# syntax. Used to validate the parts of RELATE/UPSERT/UPDATE that name a
# table or edge-relation and therefore can't be bound as a query parameter
# (SurrealQL only allows binding record/table *values*, not identifiers in
# that position).
_IDENTIFIER_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


def _ensure_safe_identifier(value: str, kind: str) -> str:
    """Validate a table/relationship name before it is interpolated into a query."""
    if not isinstance(value, str) or not _IDENTIFIER_RE.match(value):
        raise ValueError(f"Invalid {kind} name: {value!r}")
    return value


def _get_env_or_default(name: str, default: str) -> str:
    value = os.getenv(name)
    return value if value else default


def get_database_url() -> str:
    """Get database URL with backward compatibility"""
    surreal_url = os.getenv("SURREAL_URL")
    if surreal_url:
        return surreal_url

    # Fallback to the legacy variables. SURREAL_ADDRESS may already carry the
    # port ("host:8000", "[::1]:8000"); SURREAL_PORT only applies when it doesn't.
    address = os.getenv("SURREAL_ADDRESS", "localhost")
    if ":" not in address.rsplit("]", 1)[-1]:
        address = f"{address}:{os.getenv('SURREAL_PORT', '8000')}"
    return f"ws://{address}/rpc"


def get_database_user() -> str:
    """Get the SurrealDB username (defaults to ``root`` like the password)."""
    return _get_env_or_default("SURREAL_USER", "root")


def get_database_password() -> str:
    """Get password with backward compatibility"""
    return os.getenv("SURREAL_PASSWORD") or os.getenv("SURREAL_PASS") or "root"


def get_database_namespace() -> str:
    """Get configured SurrealDB namespace."""
    return _get_env_or_default("SURREAL_NAMESPACE", "open_notebook")


def get_database_name() -> str:
    """Get configured SurrealDB database name."""
    return _get_env_or_default("SURREAL_DATABASE", "open_notebook")


def apply_database_defaults() -> None:
    """Give the job queue Open Notebook's namespace and database defaults.

    surreal-commands stores the ``command`` records and defaults both
    settings to ``test``, while Open Notebook defaults them to
    ``open_notebook``. With the variables unset the two used different
    databases, and every read of ``command`` through Open Notebook's own
    connection (the sources list, podcast episode status) found nothing
    (#1466). Writing the resolved values back keeps an explicitly set value
    and makes both libraries read the same one. surreal-commands reads the
    environment when it first connects, so this runs once at startup, in the
    API and in the worker.
    """
    os.environ["SURREAL_NAMESPACE"] = get_database_namespace()
    os.environ["SURREAL_DATABASE"] = get_database_name()


def parse_record_ids(obj: Any) -> Any:
    """Recursively parse and convert RecordIDs into strings."""
    if isinstance(obj, dict):
        return {k: parse_record_ids(v) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [parse_record_ids(item) for item in obj]
    elif isinstance(obj, RecordID):
        return str(obj)
    return obj


def ensure_record_id(value: Union[str, RecordID]) -> RecordID:
    """Ensure a value is a RecordID.

    Normalises double-prefixed IDs like ``source:source:xyz`` down to
    ``source:xyz`` because LLM outputs occasionally emit citations that
    re-prepend the type prefix (e.g. `[source:source:abc]`). Without this,
    the fetch endpoint would receive a malformed ID and 404.
    """
    if isinstance(value, RecordID):
        return value
    if isinstance(value, str) and ":" in value:
        table, _, rest = value.partition(":")
        while rest.startswith(f"{table}:"):
            rest = rest[len(table) + 1 :]
        value = f"{table}:{rest}"
    return RecordID.parse(value)


# ---------------------------------------------------------------------------
# Shared connection
#
# One signed-in AsyncSurreal websocket per running event loop, created lazily
# on first use and reused by every repo_* call on that loop (previously each
# call opened a socket, signed in, selected the namespace and closed it again).
# The API serves all requests from one loop, so it shares one connection; the
# worker's loop gets its own; `asyncio.run()` helpers get a throwaway one.
#
# Connection-level failures (socket closed, server restarted) drop the cached
# connection and the operation is retried once on a fresh one.
# ---------------------------------------------------------------------------

# Exceptions that mean "the socket is gone", as opposed to a query error.
CONNECTION_ERRORS: Tuple[type[BaseException], ...] = (
    ConnectionClosed,
    WebSocketException,
    ConnectionError,
    OSError,
    asyncio.IncompleteReadError,
)

_connections: Dict[int, Tuple["weakref.ref[asyncio.AbstractEventLoop]", Any]] = {}
_loop_locks: Dict[int, asyncio.Lock] = {}
_locks_guard = threading.Lock()


def _loop_key() -> Tuple[int, asyncio.AbstractEventLoop]:
    loop = asyncio.get_running_loop()
    return id(loop), loop


def _lock_for(loop_id: int) -> asyncio.Lock:
    # asyncio.Lock binds to the loop it is first used on, so keep one per loop.
    with _locks_guard:
        lock = _loop_locks.get(loop_id)
        if lock is None:
            lock = asyncio.Lock()
            _loop_locks[loop_id] = lock
        return lock


async def _open_connection() -> Any:
    db = AsyncSurreal(get_database_url())
    await db.signin(
        {
            "username": get_database_user(),
            "password": get_database_password(),
        }
    )
    await db.use(get_database_namespace(), get_database_name())
    return db


async def _get_connection() -> Any:
    """Return the shared connection for the running loop, creating it if needed."""
    loop_id, loop = _loop_key()
    async with _lock_for(loop_id):
        entry = _connections.get(loop_id)
        if entry is not None:
            loop_ref, db = entry
            if loop_ref() is loop:
                return db
            # id() was recycled by a new loop after the old one was collected;
            # its socket is unusable here, so discard the stale entry.
            _connections.pop(loop_id, None)
        db = await _open_connection()
        _connections[loop_id] = (weakref.ref(loop), db)
        return db


async def _drop_connection() -> None:
    """Forget the running loop's connection (closing it best-effort)."""
    loop_id, _ = _loop_key()
    entry = _connections.pop(loop_id, None)
    if entry is None:
        return
    _, db = entry
    try:
        await db.close()
    except Exception as e:  # pragma: no cover - close() already swallows most
        logger.debug(f"Ignoring error while closing stale DB connection: {e}")


async def close_connections() -> None:
    """Close the running loop's shared connection (call from lifespan shutdown)."""
    await _drop_connection()


def _reset_connection_cache() -> None:
    """Forget every cached connection without closing it. Test helper."""
    _connections.clear()
    with _locks_guard:
        _loop_locks.clear()


R = TypeVar("R")


async def _with_connection(operation: Callable[[Any], Awaitable[R]]) -> R:
    """Run ``operation(db)`` on the shared connection, reconnecting once.

    A connection-level error discards the cached connection and retries the
    operation exactly once on a fresh one. Query errors propagate unchanged.
    """
    db = await _get_connection()
    try:
        return await operation(db)
    except CONNECTION_ERRORS as e:
        logger.warning(f"Database connection lost ({e!r}); reconnecting")
        await _drop_connection()
    db = await _get_connection()
    return await operation(db)


@asynccontextmanager
async def db_connection() -> AsyncIterator[Any]:
    """Yield the shared connection for the running loop.

    Kept as a context manager so callers (migrations, health checks) are
    unchanged. A connection-level error inside the block drops the cached
    connection so the next caller reconnects; the block itself is not retried.
    """
    db = await _get_connection()
    try:
        yield db
    except CONNECTION_ERRORS:
        await _drop_connection()
        raise


def _log_db_error(e: Exception) -> None:
    """Log a DB failure at ERROR with the traceback only at DEBUG."""
    logger.error(str(e))
    logger.opt(exception=e).debug("Database operation failed")


async def repo_query(
    query_str: str, vars: Optional[Dict[str, Any]] = None
) -> List[Dict[str, Any]]:
    """Execute a SurrealQL query and return the results"""

    async def _run(connection: Any) -> Any:
        return await connection.query(query_str, vars)

    try:
        result = parse_record_ids(await _with_connection(_run))
        if isinstance(result, str):
            raise RuntimeError(result)
        return result
    except RuntimeError as e:
        # RuntimeError is raised for retriable transaction conflicts - log at debug to avoid noise
        logger.debug(str(e))
        raise
    except Exception as e:
        _log_db_error(e)
        raise


async def repo_create(table: str, data: Dict[str, Any]) -> Dict[str, Any]:
    """Create a new record in the specified table"""
    # Remove 'id' attribute if it exists in data
    data.pop("id", None)
    data["created"] = datetime.now(timezone.utc)
    data["updated"] = datetime.now(timezone.utc)
    try:
        result = parse_record_ids(
            await _with_connection(lambda connection: connection.insert(table, data))
        )
        # SurrealDB may return a string error message instead of the expected record
        if isinstance(result, str):
            raise RuntimeError(result)
        return result
    except RuntimeError as e:
        logger.error(str(e))
        raise
    except Exception as e:
        _log_db_error(e)
        raise RuntimeError("Failed to create record")


async def repo_relate(
    source: Union[str, RecordID],
    relationship: str,
    target: Union[str, RecordID],
    data: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Create a relationship between two records with optional data"""
    if data is None:
        data = {}
    # relationship is an edge-table name, not a record value, so it can't be
    # bound as a query parameter; validate it against an identifier allowlist
    # instead of trusting the caller. source/target are always bound.
    _ensure_safe_identifier(relationship, "relationship")
    query = f"RELATE $source->{relationship}->$target CONTENT $data;"
    # logger.debug(f"Relate query: {query}")

    return await repo_query(
        query,
        {
            "source": ensure_record_id(source),
            "target": ensure_record_id(target),
            "data": data,
        },
    )


async def repo_upsert(
    table: str, id: Optional[str], data: Dict[str, Any], add_timestamp: bool = False
) -> List[Dict[str, Any]]:
    """Create or update a record in the specified table"""
    data.pop("id", None)
    if add_timestamp:
        data["updated"] = datetime.now(timezone.utc)
    _ensure_safe_identifier(table, "table")
    target: Union[RecordID, Table] = ensure_record_id(id) if id else Table(table)
    query = "UPSERT $target MERGE $data;"
    return await repo_query(query, {"target": target, "data": data})


async def repo_update(
    table: str, id: Union[str, RecordID], data: Dict[str, Any]
) -> List[Dict[str, Any]]:
    """Update an existing record by table and id"""
    # If id already contains the table name, use it as is
    try:
        _ensure_safe_identifier(table, "table")
        if isinstance(id, RecordID):
            record_id: RecordID = id
        elif ":" in id and id.startswith(f"{table}:"):
            record_id = ensure_record_id(id)
        else:
            record_id = RecordID(table, id)
        data.pop("id", None)
        if "created" in data and isinstance(data["created"], str):
            data["created"] = datetime.fromisoformat(data["created"])
        data["updated"] = datetime.now(timezone.utc)
        query = "UPDATE $target MERGE $data;"
        # logger.debug(f"Update query: {query}")
        result = await repo_query(query, {"target": record_id, "data": data})
        # if isinstance(result, list):
        #     return [_return_data(item) for item in result]
        return parse_record_ids(result)
    except Exception as e:
        raise RuntimeError(f"Failed to update record: {str(e)}")


async def repo_delete(record_id: Union[str, RecordID]):
    """Delete a record by record id"""

    try:
        async with db_connection() as connection:
            result = await connection.delete(ensure_record_id(record_id))
    except Exception as e:
        _log_db_error(e)
        raise RuntimeError(f"Failed to delete record: {str(e)}")
    # SurrealDB may return a string error message (e.g. a retriable transaction
    # conflict) instead of raising; don't report that as a successful delete
    if isinstance(result, str):
        logger.debug(result)
        raise DatabaseOperationError(f"Failed to delete record: {result}")
    return result


async def repo_insert(
    table: str,
    data: List[Dict[str, Any]],
    batch_size: int = 50,
) -> List[Dict[str, Any]]:
    """Insert records in bounded batches using a single database connection."""
    if not data:
        return []
    if isinstance(data, dict):
        data = [data]

    results = []
    if batch_size <= 0:
        raise ValueError("batch_size must be greater than zero")
    async with db_connection() as connection:
        for i in range(0, len(data), batch_size):
            chunk = data[i : i + batch_size]
            try:
                result = parse_record_ids(await connection.insert(table, chunk))
                # SurrealDB may return a string error message instead of the expected records
                if isinstance(result, str):
                    raise RuntimeError(result)
                if isinstance(result, list):
                    results.extend(result)
                elif result is not None:
                    results.append(result)
            except RuntimeError as e:
                # Log transaction conflicts at debug level (they are expected during concurrent operations)
                error_str = str(e).lower()
                if "transaction" in error_str or "conflict" in error_str:
                    logger.debug(str(e))
                else:
                    logger.error(str(e))
                raise
            except Exception as e:
                _log_db_error(e)
                raise RuntimeError("Failed to create record")
    return results
