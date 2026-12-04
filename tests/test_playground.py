"""Playground: pane placement, the agent loop, and the board/pane routes."""

import json
from typing import Any, List
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from open_notebook.domain.playground import (
    PANE_GAP,
    ROW_LIMIT,
    PlaygroundBoard,
    PlaygroundPane,
    next_pane_place,
    next_z,
)


def _pane(x: float, y: float, w: float = 400, h: float = 300, z: int = 1):
    return PlaygroundPane(
        id=f"playground_pane:p{x}_{y}",
        board="playground_board:b",
        title="t",
        kind="markdown",
        content="c",
        x=x,
        y=y,
        w=w,
        h=h,
        z=z,
    )


class TestPlacement:
    def test_first_pane_at_origin(self):
        assert next_pane_place([], 400, 300) == (0.0, 0.0)

    def test_next_pane_goes_right_of_everything(self):
        panes = [_pane(0, 0), _pane(100, 400)]
        assert next_pane_place(panes, 400, 300) == (500 + PANE_GAP, 0)

    def test_wraps_to_new_row_past_the_limit(self):
        panes = [_pane(0, 0, w=ROW_LIMIT - 100)]
        assert next_pane_place(panes, 400, 300) == (0, 300 + PANE_GAP)

    def test_next_z_is_above_the_top(self):
        assert next_z([]) == 1
        assert next_z([_pane(0, 0, z=3), _pane(1, 1, z=7)]) == 8


class _FakeLLM:
    """Plays back a script of AIMessages, recording what it was sent."""

    def __init__(self, script: List[AIMessage]):
        self.script = list(script)
        self.calls: List[Any] = []

    def bind_tools(self, tools):
        self.tools = tools
        return self

    async def ainvoke(self, msgs):
        self.calls.append(list(msgs))
        return self.script.pop(0)


def _board(**kw) -> PlaygroundBoard:
    return PlaygroundBoard(id="playground_board:b", name="Board", **kw)


async def _run(board, llm, text="make a diagram", panes=None):
    from open_notebook.graphs import playground as agent

    saved: List[PlaygroundPane] = []

    async def fake_save(self):
        self.id = f"playground_pane:new{len(saved)}"
        saved.append(self)

    with (
        patch.object(agent, "provision_agent_model", AsyncMock(return_value=llm)),
        patch.object(
            agent,
            "load_scope",
            AsyncMock(return_value=agent.Scope([], everything=True)),
        ),
        patch.object(
            PlaygroundBoard, "get_panes", AsyncMock(return_value=list(panes or []))
        ),
        patch.object(PlaygroundPane, "save", fake_save),
    ):
        events = [e async for e in agent.run_playground_agent(board, text)]
    return events, saved


class TestAgentLoop:
    @pytest.mark.asyncio
    async def test_creates_a_pane_then_replies(self):
        llm = _FakeLLM(
            [
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": "c1",
                            "name": "create_pane",
                            "args": {
                                "title": "Flow",
                                "kind": "mermaid",
                                "content": "graph TD; A-->B",
                            },
                        }
                    ],
                ),
                AIMessage(content="<think>done?</think>I drew the flow."),
            ]
        )
        events, saved = await _run(_board(), llm)

        assert len(saved) == 1 and saved[0].kind == "mermaid"
        pane_events = [e for e in events if e["type"] == "pane"]
        assert pane_events[0]["op"] == "created"
        assert pane_events[0]["pane"]["title"] == "Flow"
        final = events[-1]
        assert final == {
            "type": "message",
            "content": "I drew the flow.",
            "panes": ["playground_pane:new0"],
        }
        # The tool result went back to the model with its call id.
        tool_msg = llm.calls[1][-1]
        assert tool_msg.tool_call_id == "c1"
        assert "Created pane" in tool_msg.content

    @pytest.mark.asyncio
    async def test_rejects_an_unknown_kind_without_saving(self):
        llm = _FakeLLM(
            [
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": "c1",
                            "name": "create_pane",
                            "args": {"title": "x", "kind": "pdf", "content": "x"},
                        }
                    ],
                ),
                AIMessage(content="Sorry."),
            ]
        )
        events, saved = await _run(_board(), llm)
        assert saved == []
        assert "Unknown kind" in llm.calls[1][-1].content
        assert events[-1]["content"] == "Sorry."

    @pytest.mark.asyncio
    async def test_unknown_tool_is_reported_to_the_model(self):
        llm = _FakeLLM(
            [
                AIMessage(
                    content="",
                    tool_calls=[{"id": "c1", "name": "rm_rf", "args": {}}],
                ),
                AIMessage(content="ok"),
            ]
        )
        events, _ = await _run(_board(), llm)
        assert "no tool called" in llm.calls[1][-1].content
        assert events[-1]["content"] == "ok"

    @pytest.mark.asyncio
    async def test_history_and_board_reach_the_prompt(self):
        llm = _FakeLLM([AIMessage(content="hi")])
        board = _board(
            messages=[
                {"role": "user", "content": "earlier question"},
                {"role": "assistant", "content": "earlier answer"},
            ]
        )
        await _run(board, llm, text="now", panes=[_pane(0, 0)])
        sent = llm.calls[0]
        assert "playground_pane:p0_0" in sent[0].content  # pane listed in system prompt
        assert [m.content for m in sent[1:]] == [
            "earlier question",
            "earlier answer",
            "now",
        ]

    @pytest.mark.asyncio
    async def test_current_turn_already_stored_is_sent_once(self):
        # The router saves the user's turn before the agent runs.
        llm = _FakeLLM([AIMessage(content="hi")])
        board = _board(
            messages=[
                {"role": "user", "content": "earlier question"},
                {"role": "assistant", "content": "earlier answer"},
                {"role": "user", "content": "now"},
            ]
        )
        await _run(board, llm, text="now")
        assert [m.content for m in llm.calls[0][1:]] == [
            "earlier question",
            "earlier answer",
            "now",
        ]

    @pytest.mark.asyncio
    async def test_stops_after_max_steps(self):
        from open_notebook.graphs import playground as agent

        loop_call = AIMessage(
            content="",
            tool_calls=[{"id": "c", "name": "list_notebooks", "args": {}}],
        )
        llm = _FakeLLM([loop_call] * agent.MAX_STEPS)
        events, _ = await _run(_board(), llm)
        assert "too many steps" in events[-1]["content"]


class TestOutputLimit:
    @pytest.mark.asyncio
    async def test_truncated_empty_reply_says_so(self):
        cut = AIMessage(content="", response_metadata={"finish_reason": "MAX_TOKENS"})
        events, _ = await _run(_board(), _FakeLLM([cut]))
        assert "output limit" in events[-1]["content"]

    @pytest.mark.asyncio
    async def test_agent_asks_every_provider_for_room_to_write(self):
        from open_notebook.graphs import playground as agent

        defaults = AsyncMock()
        defaults.default_tools_model = "model:g"
        record = AsyncMock()
        record.provider = "google"
        with (
            patch.object(
                agent.model_manager, "get_defaults", AsyncMock(return_value=defaults)
            ),
            patch.object(agent.Model, "get", AsyncMock(return_value=record)),
            patch.object(agent, "provision_langchain_model", AsyncMock()) as prov,
        ):
            await agent.provision_agent_model(_board(), "prompt")
        assert prov.call_args.kwargs == {"max_tokens": agent.AGENT_MAX_TOKENS}

        record.provider = "ollama"
        with (
            patch.object(
                agent.model_manager, "get_defaults", AsyncMock(return_value=defaults)
            ),
            patch.object(agent.Model, "get", AsyncMock(return_value=record)),
            patch.object(agent, "provision_langchain_model", AsyncMock()) as prov,
        ):
            await agent.provision_agent_model(_board(), "prompt")
        assert prov.call_args.kwargs["num_ctx"] == agent.OLLAMA_NUM_CTX


class _RejectOnceLLM(_FakeLLM):
    """Raises `error` on the first call, then plays back the script."""

    def __init__(self, error: Exception, script: List[AIMessage]):
        super().__init__(script)
        self.error: Exception | None = error

    async def ainvoke(self, msgs):
        if self.error is not None:
            err, self.error = self.error, None
            raise err
        return await super().ainvoke(msgs)


class TestOutputCapFallback:
    @pytest.mark.asyncio
    async def test_retries_uncapped_when_the_cap_is_rejected(self):
        from open_notebook.graphs import playground as agent

        llm = _RejectOnceLLM(
            RuntimeError("max_tokens: 16384 > 8192, which is the maximum allowed"),
            [AIMessage(content="done")],
        )
        prov = AsyncMock(return_value=llm)
        with (
            patch.object(agent, "provision_agent_model", prov),
            patch.object(
                agent, "load_scope", AsyncMock(return_value=agent.Scope([], True))
            ),
            patch.object(PlaygroundBoard, "get_panes", AsyncMock(return_value=[])),
        ):
            events = [e async for e in agent.run_playground_agent(_board(), "hi")]
        assert events[-1]["content"] == "done"
        assert prov.await_args_list[-1].kwargs == {"cap_output": False}

    @pytest.mark.asyncio
    async def test_other_errors_are_not_retried(self):
        llm = _RejectOnceLLM(RuntimeError("connection refused"), [])
        with pytest.raises(RuntimeError, match="connection refused"):
            await _run(_board(), llm)

    def test_uncapped_provisioning_sends_no_max_tokens(self):
        from open_notebook.graphs import playground as agent

        assert agent.rejects_max_tokens(RuntimeError("max_output_tokens too high"))
        assert not agent.rejects_max_tokens(RuntimeError("rate limited"))


class TestKeepalive:
    @pytest.mark.asyncio
    async def test_idle_gaps_yield_keepalives_and_events_pass_through(self):
        import asyncio

        from api.routers.playground import _with_keepalive

        async def slow():
            await asyncio.sleep(0.05)
            yield {"type": "message"}

        out = [e async for e in _with_keepalive(slow(), 0.01)]
        assert out[-1] == {"type": "message"}
        assert None in out[:-1]

    @pytest.mark.asyncio
    async def test_closing_early_closes_the_agent(self):
        import asyncio

        from api.routers.playground import _with_keepalive

        closed = []

        async def forever():
            try:
                while True:
                    await asyncio.sleep(1)
                    yield {"type": "status"}
            finally:
                closed.append(True)

        gen = _with_keepalive(forever(), 0.01)
        assert await gen.__anext__() is None
        await gen.aclose()
        assert closed == [True]


class TestScope:
    @pytest.mark.asyncio
    async def test_restricted_scope_only_has_its_members(self):
        from open_notebook.graphs import playground as agent

        nb = AsyncMock()
        nb.id = "notebook:a"
        scope = agent.Scope([nb], everything=False)
        with patch.object(
            agent,
            "repo_query",
            AsyncMock(side_effect=[["source:in"], ["note:in"]]),
        ):
            assert await scope.has("source:in")
            assert await scope.has("note:in")
            assert not await scope.has("source:out")
        assert scope.has_notebook("notebook:a")
        assert not scope.has_notebook("notebook:b")

    @pytest.mark.asyncio
    async def test_everything_scope_has_all(self):
        from open_notebook.graphs import playground as agent

        assert await agent.Scope([], everything=True).has("source:any")
        assert await agent.Scope([], everything=True).has("note:any")

    @pytest.mark.asyncio
    async def test_scope_never_has_other_tables(self):
        from open_notebook.graphs import playground as agent

        assert not await agent.Scope([], everything=True).has("credential:x")
        assert not await agent.Scope([], everything=True).has("playground_board:b")


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


class TestRoutes:
    def test_rejects_a_foreign_id(self, client):
        assert client.get("/api/playground/boards/notebook:x").status_code == 404
        assert client.delete("/api/playground/panes/source:x").status_code == 404

    def test_pane_update_validates_size(self, client):
        r = client.patch("/api/playground/panes/playground_pane:x", json={"w": 5})
        assert r.status_code == 422

    def test_chat_streams_events_and_keeps_both_turns(self, client):
        board = _board()

        async def fake_agent(b, text):
            yield {"type": "status", "label": "Thinking"}
            yield {"type": "message", "content": "made it", "panes": ["p1"]}

        appended: List[Any] = []

        async def fake_append(self, new):
            appended.extend(new)

        with (
            patch(
                "api.routers.playground.PlaygroundBoard.get",
                AsyncMock(return_value=board),
            ),
            patch("api.routers.playground.run_playground_agent", fake_agent),
            patch.object(PlaygroundBoard, "append_messages", fake_append),
        ):
            r = client.post(
                "/api/playground/boards/playground_board:b/chat",
                json={"message": " hello "},
            )
        assert r.status_code == 200
        events = [
            json.loads(line[6:])
            for line in r.text.splitlines()
            if line.startswith("data: ")
        ]
        assert [e["type"] for e in events] == ["status", "message", "complete"]
        assert [m["role"] for m in appended] == ["user", "assistant"]
        assert appended[0]["content"] == "hello"
        assert appended[1]["panes"] == ["p1"]

    def test_chat_reports_agent_failure_as_an_event(self, client):
        async def broken(b, text):
            raise RuntimeError("boom")
            yield  # pragma: no cover

        with (
            patch(
                "api.routers.playground.PlaygroundBoard.get",
                AsyncMock(return_value=_board()),
            ),
            patch("api.routers.playground.run_playground_agent", broken),
            patch.object(PlaygroundBoard, "append_messages", AsyncMock()),
        ):
            r = client.post(
                "/api/playground/boards/playground_board:b/chat",
                json={"message": "hi"},
            )
        assert '"type": "error"' in r.text
