"""Playground: boards, the panes on them, and the agent that builds them."""

import asyncio
import json
from datetime import datetime
from typing import Any, AsyncGenerator, Dict, List, Optional

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from loguru import logger

from api.models import (
    PlaygroundBoardCreate,
    PlaygroundBoardResponse,
    PlaygroundBoardSummary,
    PlaygroundBoardUpdate,
    PlaygroundChatRequest,
    PlaygroundPaneResponse,
    PlaygroundPaneUpdate,
    PlaygroundRestoreRequest,
)
from open_notebook.database.repository import repo_query
from open_notebook.domain.playground import PlaygroundBoard, PlaygroundPane
from open_notebook.exceptions import InvalidInputError, NotFoundError
from open_notebook.graphs.playground import run_playground_agent

router = APIRouter()


def _iso(value: Any) -> Optional[str]:
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value) if value else None


def _pane_out(p: PlaygroundPane) -> PlaygroundPaneResponse:
    return PlaygroundPaneResponse(
        id=str(p.id),
        board=p.board,
        title=p.title,
        kind=p.kind,
        content=p.content,
        x=p.x,
        y=p.y,
        w=p.w,
        h=p.h,
        z=p.z,
        tint=p.tint,
        created=_iso(p.created),
        updated=_iso(p.updated),
    )


async def _board_out(b: PlaygroundBoard) -> PlaygroundBoardResponse:
    panes = await b.get_panes()
    return PlaygroundBoardResponse(
        id=str(b.id),
        name=b.name,
        notebook_ids=b.notebook_ids,
        viewport=b.viewport,
        messages=b.messages,
        model_override=b.model_override,
        panes=[_pane_out(p) for p in panes],
        created=_iso(b.created),
        updated=_iso(b.updated),
    )


async def _get_board(board_id: str) -> PlaygroundBoard:
    if not board_id.startswith("playground_board:"):
        raise NotFoundError(f"Board {board_id} not found")
    return await PlaygroundBoard.get(board_id)


async def _get_pane(pane_id: str) -> PlaygroundPane:
    if not pane_id.startswith("playground_pane:"):
        raise NotFoundError(f"Pane {pane_id} not found")
    return await PlaygroundPane.get(pane_id)


@router.get("/playground/boards", response_model=List[PlaygroundBoardSummary])
async def list_boards():
    boards = await PlaygroundBoard.get_all(order_by="updated desc")
    counts = await repo_query(
        "SELECT board, count() AS n FROM playground_pane GROUP BY board"
    )
    by_board = {str(c.get("board")): int(c.get("n") or 0) for c in counts or []}
    return [
        PlaygroundBoardSummary(
            id=str(b.id),
            name=b.name,
            notebook_ids=b.notebook_ids,
            pane_count=by_board.get(str(b.id), 0),
            updated=_iso(b.updated),
        )
        for b in boards
    ]


@router.post("/playground/boards", response_model=PlaygroundBoardResponse)
async def create_board(body: PlaygroundBoardCreate):
    board = PlaygroundBoard(name=body.name.strip(), notebook_ids=body.notebook_ids)
    await board.save()
    return await _board_out(board)


@router.get("/playground/boards/{board_id}", response_model=PlaygroundBoardResponse)
async def get_board(board_id: str):
    return await _board_out(await _get_board(board_id))


@router.patch("/playground/boards/{board_id}", response_model=PlaygroundBoardResponse)
async def update_board(board_id: str, body: PlaygroundBoardUpdate):
    board = await _get_board(board_id)
    data: Dict[str, Any] = {}
    if body.name is not None:
        if not body.name.strip():
            raise InvalidInputError("Board name cannot be empty")
        data["name"] = body.name.strip()
    if body.notebook_ids is not None:
        data["notebook_ids"] = list(dict.fromkeys(body.notebook_ids))
    if body.viewport is not None:
        data["viewport"] = body.viewport.model_dump()
    if "model_override" in body.model_fields_set:
        data["model_override"] = body.model_override or None
    if data:
        await board.set_fields(data)
    return await _board_out(board)


@router.delete("/playground/boards/{board_id}")
async def delete_board(board_id: str):
    board = await _get_board(board_id)
    await board.delete_with_panes()
    return {"deleted": board_id}


@router.post(
    "/playground/boards/{board_id}/duplicate", response_model=PlaygroundBoardResponse
)
async def duplicate_board(board_id: str):
    src = await _get_board(board_id)
    copy = PlaygroundBoard(
        name=f"{src.name} (copy)"[:120],
        notebook_ids=src.notebook_ids,
        viewport=src.viewport,
        messages=[],
        model_override=src.model_override,
    )
    await copy.save()
    for p in await src.get_panes():
        await PlaygroundPane(
            board=str(copy.id),
            title=p.title,
            kind=p.kind,
            content=p.content,
            x=p.x,
            y=p.y,
            w=p.w,
            h=p.h,
            z=p.z,
            tint=p.tint,
        ).save()
    return await _board_out(copy)


@router.post(
    "/playground/boards/{board_id}/clear", response_model=List[PlaygroundPaneResponse]
)
async def clear_board(board_id: str):
    """Remove every pane from the board. Returns what was removed, so the page
    can offer to put it back (`/panes/restore`)."""
    board = await _get_board(board_id)
    panes = await board.get_panes()
    await repo_query(
        "DELETE playground_pane WHERE board = $board", {"board": str(board.id)}
    )
    return [_pane_out(p) for p in panes]


@router.post(
    "/playground/boards/{board_id}/panes/restore",
    response_model=List[PlaygroundPaneResponse],
)
async def restore_panes(board_id: str, body: PlaygroundRestoreRequest):
    board = await _get_board(board_id)
    out: List[PlaygroundPaneResponse] = []
    for spec in body.panes:
        pane = PlaygroundPane(board=str(board.id), **spec.model_dump())
        await pane.save()
        out.append(_pane_out(pane))
    return out


@router.patch("/playground/panes/{pane_id}", response_model=PlaygroundPaneResponse)
async def update_pane(pane_id: str, body: PlaygroundPaneUpdate):
    pane = await _get_pane(pane_id)
    data = body.model_dump(exclude_unset=True)
    if "title" in data and data["title"] is not None:
        data["title"] = data["title"].strip()
        if not data["title"]:
            raise InvalidInputError("Pane title cannot be empty")
    data = {k: v for k, v in data.items() if v is not None or k == "tint"}
    if data:
        await pane.set_fields(data)
    return _pane_out(pane)


@router.delete("/playground/panes/{pane_id}")
async def delete_pane(pane_id: str):
    pane = await _get_pane(pane_id)
    await pane.delete()
    return {"deleted": pane_id}


def _sse(event: Dict[str, Any]) -> str:
    return f"data: {json.dumps(event, default=str)}\n\n"


# A model call can run for minutes with nothing to send. An SSE comment every
# KEEPALIVE_SECONDS keeps the stream from looking idle to the Next.js proxy and
# the browser watchdog, which would otherwise cut it off.
KEEPALIVE_SECONDS = 15.0
KEEPALIVE = ": keepalive\n\n"


async def _with_keepalive(
    events: AsyncGenerator[Dict[str, Any], None], interval: float
) -> AsyncGenerator[Optional[Dict[str, Any]], None]:
    """Yield each event from `events`, and None after every `interval` seconds
    without one."""
    pending: Optional[asyncio.Task] = None
    try:
        while True:
            if pending is None:
                pending = asyncio.ensure_future(events.__anext__())
            done, _ = await asyncio.wait({pending}, timeout=interval)
            if not done:
                yield None
                continue
            try:
                event = pending.result()
            except StopAsyncIteration:
                return
            finally:
                pending = None
            yield event
    finally:
        if pending is not None:
            pending.cancel()
            # Let the cancelled step unwind before closing the generator it is running in.
            await asyncio.gather(pending, return_exceptions=True)
        await events.aclose()


async def stream_playground_chat(
    board: PlaygroundBoard, message: str
) -> AsyncGenerator[str, None]:
    now = datetime.now().isoformat(timespec="seconds")
    # The user's turn is kept even if the agent then fails, so it stays in the thread.
    await board.append_messages([{"role": "user", "content": message, "at": now}])
    try:
        async for event in _with_keepalive(
            run_playground_agent(board, message), KEEPALIVE_SECONDS
        ):
            if event is None:
                yield KEEPALIVE
                continue
            if event["type"] == "message":
                await board.append_messages(
                    [
                        {
                            "role": "assistant",
                            "content": event["content"],
                            "panes": event.get("panes", []),
                            "at": datetime.now().isoformat(timespec="seconds"),
                        }
                    ]
                )
            yield _sse(event)
        yield _sse({"type": "complete"})
    except Exception as e:
        from open_notebook.utils.error_classifier import classify_error

        _, user_message = classify_error(e)
        logger.opt(exception=e).error(f"Playground agent failed: {e}")
        yield _sse({"type": "error", "message": user_message})


@router.post("/playground/boards/{board_id}/chat")
async def playground_chat(board_id: str, body: PlaygroundChatRequest):
    board = await _get_board(board_id)
    return StreamingResponse(
        stream_playground_chat(board, body.message.strip()),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
