"""Worker startup requeues commands stranded in 'running'."""

from unittest.mock import AsyncMock, patch

import pytest

from commands import requeue


@pytest.mark.asyncio
async def test_requeue_resets_running_rows():
    with patch.object(
        requeue,
        "repo_query",
        new=AsyncMock(side_effect=[[], [{"id": "command:a"}, {"id": "command:b"}]]),
    ) as q:
        assert await requeue.requeue_stranded_commands() == 2
    sql = q.await_args_list[1].args[0]
    assert "status = 'running'" in sql and "SET status = 'new'" in sql
    assert "requeued = (requeued ?? 0) + 1" in sql
    assert "TIMEOUT" in sql


@pytest.mark.asyncio
async def test_unsafe_and_exhausted_commands_fail_first():
    with patch.object(
        requeue,
        "repo_query",
        new=AsyncMock(
            side_effect=[[{"id": "command:p", "name": "generate_podcast"}], []]
        ),
    ) as q:
        assert await requeue.requeue_stranded_commands() == 0
    sql, params = q.await_args_list[0].args
    assert "SET status = 'failed'" in sql and "status = 'running'" in sql
    assert "name IN $unsafe" in sql and "(requeued ?? 0) >= $max" in sql
    assert "generate_podcast" in params["unsafe"]
    assert "create_insight" in params["unsafe"]
    assert params["max"] == requeue.MAX_REQUEUES


@pytest.mark.asyncio
async def test_requeue_with_nothing_stranded():
    with patch.object(requeue, "repo_query", new=AsyncMock(return_value=[])):
        assert await requeue.requeue_stranded_commands() == 0


def test_hook_is_noop_outside_worker(monkeypatch):
    monkeypatch.setattr(requeue.sys, "argv", ["uvicorn"])
    with patch.object(requeue, "_run_in_fresh_loop") as run:
        assert requeue.requeue_on_worker_start() == 0
    run.assert_not_called()


def test_hook_runs_in_worker(monkeypatch):
    monkeypatch.setattr(requeue.sys, "argv", ["/app/.venv/bin/surreal-commands-worker"])
    with patch.object(requeue, "_run_in_fresh_loop", return_value=3) as run:
        assert requeue.requeue_on_worker_start() == 3
    run.assert_called_once()


def test_hook_can_be_disabled(monkeypatch):
    monkeypatch.setattr(requeue.sys, "argv", ["surreal-commands-worker"])
    monkeypatch.setenv("OPEN_NOTEBOOK_WORKER_REQUEUE_STRANDED", "false")
    with patch.object(requeue, "_run_in_fresh_loop") as run:
        assert requeue.requeue_on_worker_start() == 0
    run.assert_not_called()


def test_fresh_loop_runs_query(monkeypatch):
    with patch.object(
        requeue,
        "repo_query",
        new=AsyncMock(side_effect=[[], [{"id": "command:x"}]]),
    ):
        assert requeue._run_in_fresh_loop() == 1


def test_fresh_loop_swallows_errors():
    with patch.object(
        requeue, "repo_query", new=AsyncMock(side_effect=RuntimeError("db down"))
    ):
        assert requeue._run_in_fresh_loop() == 0
