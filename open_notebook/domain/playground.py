"""Playground: a free board the agent builds artifacts onto.

A board carries its name, which notebooks the agent may draw on (none listed
means all of them), where the camera was left, and the conversation. Each
artifact on it is a pane: a kind, its content, and a place and size on the
board. Panes point back at their board by id, as a plain string.
"""

from typing import Any, ClassVar, Dict, List, Literal, Optional

from loguru import logger
from pydantic import Field

from open_notebook.database.repository import repo_query, repo_update
from open_notebook.domain.base import ObjectModel
from open_notebook.exceptions import DatabaseOperationError

PaneKind = Literal["html", "markdown", "mermaid", "svg", "sheet"]
PANE_KINDS: tuple[str, ...] = ("html", "markdown", "mermaid", "svg", "sheet")

# The size a new pane of each kind starts at, in board units (CSS px at 100%).
DEFAULT_PANE_SIZE: Dict[str, tuple[float, float]] = {
    "html": (640.0, 480.0),
    "markdown": (440.0, 380.0),
    "mermaid": (540.0, 420.0),
    "svg": (480.0, 420.0),
    "sheet": (580.0, 380.0),
}

# A pane added next to the others keeps this much board between them.
PANE_GAP = 40.0
# Past this right edge, a new pane starts a new row instead of widening the board.
ROW_LIMIT = 2000.0

# The conversation kept on a board; older turns fall off.
MAX_MESSAGES = 60


class PlaygroundBoard(ObjectModel):
    table_name: ClassVar[str] = "playground_board"
    nullable_fields: ClassVar[set[str]] = {"model_override"}

    name: str
    notebook_ids: List[str] = Field(default_factory=list)
    viewport: Dict[str, float] = Field(
        default_factory=lambda: {"x": 0.0, "y": 0.0, "s": 1.0}
    )
    messages: List[Dict[str, Any]] = Field(default_factory=list)
    model_override: Optional[str] = None

    async def get_panes(self) -> List["PlaygroundPane"]:
        if not self.id:
            return []
        try:
            rows = await repo_query(
                "SELECT * FROM playground_pane WHERE board = $board ORDER BY z ASC",
                {"board": str(self.id)},
            )
            return [PlaygroundPane(**row) for row in rows or []]
        except Exception as e:
            logger.error(f"Error fetching panes for board {self.id}: {e}")
            raise DatabaseOperationError(e)

    async def set_fields(self, data: Dict[str, Any]) -> None:
        """Merge only the given fields, so two writers to different fields of
        the same board (the camera from the page, the conversation from the
        agent) never overwrite each other."""
        if not self.id:
            raise DatabaseOperationError("Board has no id")
        await repo_update(self.table_name, str(self.id), dict(data))
        for key, value in data.items():
            if hasattr(self, key):
                setattr(self, key, value)

    async def append_messages(self, new: List[Dict[str, Any]]) -> None:
        # Re-read the stored conversation first: the copy this object was
        # loaded with may be older than what another request wrote since.
        rows = await repo_query("SELECT messages FROM $id", {"id": self._rid()})
        current = (rows[0].get("messages") if rows else None) or []
        await self.set_fields({"messages": (current + new)[-MAX_MESSAGES:]})

    async def delete_with_panes(self) -> None:
        await repo_query(
            "DELETE playground_pane WHERE board = $board", {"board": str(self.id)}
        )
        await self.delete()

    def _rid(self):
        from open_notebook.database.repository import ensure_record_id

        return ensure_record_id(str(self.id))


class PlaygroundPane(ObjectModel):
    table_name: ClassVar[str] = "playground_pane"
    nullable_fields: ClassVar[set[str]] = {"tint"}

    board: str
    title: str
    kind: PaneKind
    content: str
    x: float = 0.0
    y: float = 0.0
    w: float = 480.0
    h: float = 360.0
    z: int = 0
    tint: Optional[Literal["lake", "honey", "jade", "clay"]] = None

    async def set_fields(self, data: Dict[str, Any]) -> None:
        if not self.id:
            raise DatabaseOperationError("Pane has no id")
        await repo_update(self.table_name, str(self.id), dict(data))
        for key, value in data.items():
            if hasattr(self, key):
                setattr(self, key, value)


def next_pane_place(
    panes: List[PlaygroundPane], w: float, h: float
) -> tuple[float, float]:
    """Where a new pane of size w×h goes: to the right of everything on the
    board, level with the top; past ROW_LIMIT, a new row under everything."""
    if not panes:
        return (0.0, 0.0)
    left = min(p.x for p in panes)
    top = min(p.y for p in panes)
    right = max(p.x + p.w for p in panes)
    bottom = max(p.y + p.h for p in panes)
    if right + PANE_GAP + w <= left + ROW_LIMIT:
        return (right + PANE_GAP, top)
    return (left, bottom + PANE_GAP)


def next_z(panes: List[PlaygroundPane]) -> int:
    return (max((p.z for p in panes), default=0)) + 1
