"""
ON-23/ON-26: open_notebook/database/repository.py shares one signed-in
AsyncSurreal connection per running event loop instead of opening a new
websocket for every repo_* call, reconnects once on connection errors, and
builds a well-formed legacy URL.
"""

import asyncio
from unittest.mock import AsyncMock

import pytest
from websockets.exceptions import ConnectionClosedError

from open_notebook.database import repository as repo


class FakeSurreal:
    """Stand-in for AsyncSurreal recording lifecycle calls."""

    instances: list = []

    def __init__(self, url):
        self.url = url
        self.signin = AsyncMock(return_value="token")
        self.use = AsyncMock()
        self.close = AsyncMock()
        self.query = AsyncMock(return_value=[{"ok": 1}])
        self.insert = AsyncMock(return_value=[{"id": "t:1"}])
        self.delete = AsyncMock(return_value={"id": "t:1"})
        FakeSurreal.instances.append(self)


@pytest.fixture(autouse=True)
def fake_surreal(monkeypatch):
    FakeSurreal.instances = []
    repo._reset_connection_cache()
    monkeypatch.setattr(repo, "AsyncSurreal", FakeSurreal)
    yield
    repo._reset_connection_cache()


class TestSharedConnection:
    @pytest.mark.asyncio
    async def test_connection_is_reused_across_calls(self):
        await repo.repo_query("RETURN 1")
        await repo.repo_query("RETURN 2")
        await repo.repo_insert("t", [{"a": 1}])

        assert len(FakeSurreal.instances) == 1
        db = FakeSurreal.instances[0]
        db.signin.assert_awaited_once()
        db.use.assert_awaited_once()
        assert db.query.await_count == 2
        db.close.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_db_connection_context_manager_uses_shared_connection(self):
        async with repo.db_connection() as a:
            pass
        async with repo.db_connection() as b:
            pass
        assert a is b
        assert len(FakeSurreal.instances) == 1

    @pytest.mark.asyncio
    async def test_concurrent_first_use_opens_one_connection(self):
        await asyncio.gather(*(repo.repo_query("RETURN 1") for _ in range(5)))
        assert len(FakeSurreal.instances) == 1

    def test_each_event_loop_gets_its_own_connection(self):
        asyncio.run(repo.repo_query("RETURN 1"))
        asyncio.run(repo.repo_query("RETURN 1"))
        assert len(FakeSurreal.instances) == 2

    @pytest.mark.asyncio
    async def test_close_connections_drops_and_closes(self):
        await repo.repo_query("RETURN 1")
        await repo.close_connections()
        FakeSurreal.instances[0].close.assert_awaited_once()
        await repo.repo_query("RETURN 1")
        assert len(FakeSurreal.instances) == 2


class TestReconnect:
    @pytest.mark.asyncio
    async def test_connection_error_reconnects_and_retries_once(self):
        await repo.repo_query("RETURN 1")
        first = FakeSurreal.instances[0]
        first.query = AsyncMock(side_effect=ConnectionClosedError(None, None))

        result = await repo.repo_query("RETURN 2")

        assert result == [{"ok": 1}]
        assert len(FakeSurreal.instances) == 2
        first.close.assert_awaited_once()
        FakeSurreal.instances[1].query.assert_awaited_once_with("RETURN 2", None)

    @pytest.mark.asyncio
    async def test_persistent_connection_error_propagates_after_one_retry(self):
        await repo.repo_query("RETURN 1")
        FakeSurreal.instances[0].query = AsyncMock(side_effect=OSError("refused"))

        def failing(url):
            db = FakeSurreal(url)
            db.query = AsyncMock(side_effect=OSError("still refused"))
            return db

        repo.AsyncSurreal = failing  # type: ignore[assignment]
        with pytest.raises(OSError):
            await repo.repo_query("RETURN 2")
        assert len(FakeSurreal.instances) == 2  # exactly one reconnect attempt

    @pytest.mark.asyncio
    async def test_query_error_does_not_drop_connection(self):
        await repo.repo_query("RETURN 1")
        db = FakeSurreal.instances[0]
        db.query = AsyncMock(return_value="Transaction conflict, please retry")

        with pytest.raises(RuntimeError):
            await repo.repo_query("RETURN 2")
        assert len(FakeSurreal.instances) == 1
        db.close.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_context_manager_drops_connection_on_connection_error(self):
        with pytest.raises(ConnectionClosedError):
            async with repo.db_connection():
                raise ConnectionClosedError(None, None)
        FakeSurreal.instances[0].close.assert_awaited_once()
        await repo.repo_query("RETURN 1")
        assert len(FakeSurreal.instances) == 2


class TestConnectionConfig:
    def test_legacy_address_port_builds_valid_url(self, monkeypatch):
        monkeypatch.delenv("SURREAL_URL", raising=False)
        monkeypatch.setenv("SURREAL_ADDRESS", "db.internal")
        monkeypatch.setenv("SURREAL_PORT", "9000")
        assert repo.get_database_url() == "ws://db.internal:9000/rpc"

    def test_surreal_url_takes_precedence(self, monkeypatch):
        monkeypatch.setenv("SURREAL_URL", "ws://x:1/rpc")
        assert repo.get_database_url() == "ws://x:1/rpc"

    def test_user_defaults_to_root(self, monkeypatch):
        monkeypatch.delenv("SURREAL_USER", raising=False)
        assert repo.get_database_user() == "root"
        monkeypatch.setenv("SURREAL_USER", "")
        assert repo.get_database_user() == "root"
        monkeypatch.setenv("SURREAL_USER", "admin")
        assert repo.get_database_user() == "admin"

    @pytest.mark.asyncio
    async def test_signin_uses_configured_credentials(self, monkeypatch):
        monkeypatch.setenv("SURREAL_URL", "ws://x:1/rpc")
        monkeypatch.setenv("SURREAL_USER", "admin")
        monkeypatch.setenv("SURREAL_PASSWORD", "pw")
        monkeypatch.setenv("SURREAL_NAMESPACE", "ns")
        monkeypatch.setenv("SURREAL_DATABASE", "db")
        await repo.repo_query("RETURN 1")
        db = FakeSurreal.instances[0]
        assert db.url == "ws://x:1/rpc"
        db.signin.assert_awaited_once_with({"username": "admin", "password": "pw"})
        db.use.assert_awaited_once_with("ns", "db")
