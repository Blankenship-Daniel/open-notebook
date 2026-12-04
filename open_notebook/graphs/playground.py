"""The Playground agent: a tool-calling loop that reads the user's notebooks and
builds artifacts onto a board.

It is a plain loop rather than a LangGraph graph: the conversation lives on the
board record (not in a checkpoint), and each turn yields events as it goes so
the page can show progress and place panes the moment they are made.

Events yielded by `run_playground_agent`:
    {"type": "status", "label": str}           what the agent is doing now
    {"type": "pane", "pane": dict, "op": "created" | "updated"}
    {"type": "message", "content": str, "panes": [pane ids]}
"""

from typing import Any, AsyncGenerator, Dict, List, Optional, Set

from ai_prompter import Prompter
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.tools import BaseTool, tool
from loguru import logger

from open_notebook.ai.models import Model, model_manager
from open_notebook.ai.provision import provision_langchain_model
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.domain.notebook import (
    Note,
    Notebook,
    Source,
    text_search,
    vector_search,
)
from open_notebook.domain.playground import (
    DEFAULT_PANE_SIZE,
    PANE_KINDS,
    PlaygroundBoard,
    PlaygroundPane,
    next_pane_place,
    next_z,
)
from open_notebook.utils.text_utils import clean_thinking_content, extract_text_content

# How many model calls one user turn may take before the agent must stop.
MAX_STEPS = 16
# How much of one tool result goes back to the model.
TOOL_RESULT_LIMIT = 16_000
# How much of a source one read_source call returns.
READ_CHUNK = 12_000
# How many earlier turns of the conversation the model sees.
HISTORY_TURNS = 12
# Output room for one model call: a whole artifact is written in a single
# tool call. Provider defaults are far too small (Esperanto gives Google 850).
AGENT_MAX_TOKENS = 16_384
READABLE_PREFIXES = ("source:", "note:")
# A local model also needs a bigger context than Ollama's 8k default.
OLLAMA_NUM_CTX = 32_768
# finish/done reasons that mean the reply was cut off at the output limit.
TRUNCATED = {"MAX_TOKENS", "length", "max_tokens"}


class Scope:
    """The notebooks the agent may draw on, and the sources and notes in them."""

    def __init__(self, notebooks: List[Notebook], everything: bool):
        self.notebooks = notebooks
        self.everything = everything
        self._sources: Optional[Set[str]] = None
        self._notes: Optional[Set[str]] = None

    async def _load(self) -> None:
        if self._sources is not None:
            return
        ids = [ensure_record_id(str(nb.id)) for nb in self.notebooks if nb.id]
        if not ids:
            self._sources, self._notes = set(), set()
            return
        src = await repo_query(
            "SELECT VALUE in FROM reference WHERE out IN $nbs", {"nbs": ids}
        )
        notes = await repo_query(
            "SELECT VALUE in FROM artifact WHERE out IN $nbs", {"nbs": ids}
        )
        self._sources = {str(s) for s in src or []}
        self._notes = {str(n) for n in notes or []}

    async def has(self, item_id: str) -> bool:
        # Tools read only sources and notes: never hand another table's
        # record to them, even when every notebook is in scope.
        if not item_id.startswith(READABLE_PREFIXES):
            return False
        if self.everything:
            return True
        await self._load()
        assert self._sources is not None and self._notes is not None
        return item_id in self._sources or item_id in self._notes

    def has_notebook(self, notebook_id: str) -> bool:
        return any(str(nb.id) == notebook_id for nb in self.notebooks)


async def load_scope(board: PlaygroundBoard) -> Scope:
    if board.notebook_ids:
        notebooks: List[Notebook] = []
        for nb_id in board.notebook_ids:
            try:
                notebooks.append(await Notebook.get(nb_id))
            except Exception:
                logger.warning(f"Playground scope: notebook {nb_id} is gone")
        return Scope(notebooks, everything=False)
    notebooks = [nb for nb in await Notebook.get_all(order_by="updated desc")]
    return Scope([nb for nb in notebooks if not nb.archived], everything=True)


def _snippet(matches: Any, limit: int = 500) -> str:
    if isinstance(matches, list):
        text = " … ".join(str(m) for m in matches[:2] if m)
    else:
        text = str(matches or "")
    text = " ".join(text.split())
    return text[:limit] + ("…" if len(text) > limit else "")


def make_tools(
    board: PlaygroundBoard,
    scope: Scope,
    events: List[Dict[str, Any]],
    touched: List[str],
) -> List[BaseTool]:
    """The agent's tools, bound to one board and one scope. Pane changes are
    pushed onto `events` for the loop to send, and their ids onto `touched`."""

    @tool
    async def list_notebooks() -> str:
        """List the notebooks in scope with their ids, names and descriptions."""
        if not scope.notebooks:
            return "No notebooks are in scope."
        return "\n".join(
            f"- {nb.id}: {nb.name}" + (f" ({nb.description})" if nb.description else "")
            for nb in scope.notebooks
        )

    @tool
    async def list_items(notebook_id: str) -> str:
        """List the sources and notes in one notebook (ids and titles)."""
        if not scope.has_notebook(notebook_id):
            return f"Notebook {notebook_id} is not in scope."
        nb = await Notebook.get(notebook_id)
        sources = await nb.get_sources()
        notes = await nb.get_notes()
        lines = [f"Notebook {nb.name}: {len(sources)} sources, {len(notes)} notes"]
        lines += [f"- {s.id}: {s.title or 'Untitled source'}" for s in sources]
        lines += [f"- {n.id}: {n.title or 'Untitled note'}" for n in notes]
        return "\n".join(lines)

    @tool
    async def search(query: str, limit: int = 8) -> str:
        """Search the sources and notes in scope by meaning (or by keyword when
        no embedding model is set). Returns ids, titles and matching passages."""
        limit = max(1, min(int(limit), 20))
        try:
            if await model_manager.get_embedding_model():
                results = await vector_search(query, limit * 4, True, True, 0.2)
            else:
                results = await text_search(query, limit * 4, True, True)
        except Exception as e:
            logger.warning(f"Playground search fell back to text search: {e}")
            results = await text_search(query, limit * 4, True, True)
        lines: List[str] = []
        for r in results or []:
            parent = str(r.get("parent_id") or r.get("id") or "")
            if not parent or not await scope.has(parent):
                continue
            score = r.get("similarity", r.get("relevance"))
            head = f"- {parent}: {r.get('title') or 'Untitled'}"
            if isinstance(score, (int, float)):
                head += f" (score {score:.2f})"
            snippet = _snippet(r.get("matches"))
            lines.append(head + (f"\n  {snippet}" if snippet else ""))
            if len(lines) >= limit:
                break
        return "\n".join(lines) if lines else f'Nothing in scope matched "{query}".'

    @tool
    async def read_source(source_id: str, offset: int = 0) -> str:
        """Read a source: its insights and its full text, a chunk at a time.
        Call again with the offset it gives to read further."""
        if not await scope.has(source_id):
            return f"Source {source_id} is not in scope."
        src = await Source.get(source_id)
        text = src.full_text or ""
        offset = max(0, int(offset))
        chunk = text[offset : offset + READ_CHUNK]
        parts = [f"# {src.title or 'Untitled source'} ({src.id})"]
        if offset == 0:
            for ins in await src.get_insights():
                parts.append(f"## Insight: {ins.insight_type}\n{ins.content}")
        end = offset + len(chunk)
        parts.append(f"## Text, characters {offset}-{end} of {len(text)}\n{chunk}")
        if end < len(text):
            parts.append(f"(More: call read_source with offset={end}.)")
        return "\n\n".join(parts)

    @tool
    async def read_note(note_id: str) -> str:
        """Read a note in full."""
        if not await scope.has(note_id):
            return f"Note {note_id} is not in scope."
        note = await Note.get(note_id)
        return f"# {note.title or 'Untitled note'} ({note.id})\n\n{note.content or ''}"

    async def _own_pane(pane_id: str) -> Optional[PlaygroundPane]:
        try:
            pane = await PlaygroundPane.get(pane_id)
        except Exception:
            return None
        return pane if pane.board == str(board.id) else None

    @tool
    async def create_pane(title: str, kind: str, content: str) -> str:
        """Put a new artifact on the board. kind is one of: html, markdown,
        mermaid, svg, sheet. content is the whole artifact."""
        if kind not in PANE_KINDS:
            return f"Unknown kind {kind!r}; use one of {', '.join(PANE_KINDS)}."
        if not content.strip():
            return "The content is empty; write the whole artifact."
        panes = await board.get_panes()
        w, h = DEFAULT_PANE_SIZE[kind]
        x, y = next_pane_place(panes, w, h)
        pane = PlaygroundPane(
            board=str(board.id),
            title=title.strip()[:120] or "Untitled",
            kind=kind,  # type: ignore[arg-type]
            content=content,
            x=x,
            y=y,
            w=w,
            h=h,
            z=next_z(panes),
        )
        await pane.save()
        touched.append(str(pane.id))
        events.append({"type": "pane", "op": "created", "pane": pane_json(pane)})
        return f"Created pane {pane.id} ({kind}) titled {pane.title!r}."

    @tool
    async def get_pane(pane_id: str) -> str:
        """Read an artifact on the board: its title, kind and full content."""
        pane = await _own_pane(pane_id)
        if not pane:
            return f"There is no pane {pane_id} on this board."
        return f"Pane {pane.id}: {pane.title!r} ({pane.kind})\n\n{pane.content}"

    @tool
    async def update_pane(
        pane_id: str,
        content: Optional[str] = None,
        title: Optional[str] = None,
        kind: Optional[str] = None,
    ) -> str:
        """Change an artifact on the board. Give the whole new content, not a
        diff. Leave out what stays the same."""
        pane = await _own_pane(pane_id)
        if not pane:
            return f"There is no pane {pane_id} on this board."
        data: Dict[str, Any] = {}
        if content is not None and content.strip():
            data["content"] = content
        if title:
            data["title"] = title.strip()[:120]
        if kind:
            if kind not in PANE_KINDS:
                return f"Unknown kind {kind!r}; use one of {', '.join(PANE_KINDS)}."
            data["kind"] = kind
        if not data:
            return "Nothing to change."
        await pane.set_fields(data)
        touched.append(str(pane.id))
        events.append({"type": "pane", "op": "updated", "pane": pane_json(pane)})
        return f"Updated pane {pane.id}."

    return [
        list_notebooks,
        list_items,
        search,
        read_source,
        read_note,
        create_pane,
        get_pane,
        update_pane,
    ]


def pane_json(pane: PlaygroundPane) -> Dict[str, Any]:
    return pane.model_dump(mode="json")


def status_label(name: str, args: Dict[str, Any]) -> str:
    """A short line for the page while a tool runs."""
    if name == "search":
        return f"Searching “{str(args.get('query', ''))[:60]}”"
    if name == "read_source":
        return "Reading a source"
    if name == "read_note":
        return "Reading a note"
    if name in ("list_notebooks", "list_items"):
        return "Looking through notebooks"
    if name == "create_pane":
        return f"Building “{str(args.get('title', ''))[:60]}”"
    if name == "update_pane":
        return "Updating a pane"
    if name == "get_pane":
        return "Reading a pane"
    return "Working"


def history_messages(messages: List[Dict[str, Any]]) -> List[BaseMessage]:
    out: List[BaseMessage] = []
    for m in messages[-HISTORY_TURNS * 2 :]:
        text = str(m.get("content") or "")
        if not text:
            continue
        if m.get("role") == "user":
            out.append(HumanMessage(content=text))
        elif m.get("role") == "assistant":
            out.append(AIMessage(content=text))
    return out


def rejects_max_tokens(error: Exception) -> bool:
    """True when a provider refused the call because of the output-token cap
    (a model whose limit is below AGENT_MAX_TOKENS)."""
    text = str(error).lower()
    return any(
        k in text
        for k in (
            "max_tokens",
            "max_output_tokens",
            "max_completion_tokens",
            "maxoutputtokens",
        )
    ) or (
        "token" in text
        and any(k in text for k in ("maximum", "exceed", "too large", "limit"))
    )


async def provision_agent_model(
    board: PlaygroundBoard, prompt: str, cap_output: bool = True
):
    model_id = board.model_override or None
    kwargs: Dict[str, Any] = {"max_tokens": AGENT_MAX_TOKENS} if cap_output else {}
    record_id = model_id
    if not record_id:
        defaults = await model_manager.get_defaults()
        record_id = defaults.default_tools_model or defaults.default_chat_model
    if record_id:
        try:
            record = await Model.get(record_id)
            if record.provider == "ollama":
                kwargs["num_ctx"] = OLLAMA_NUM_CTX
        except Exception:
            pass  # provisioning below reports a missing model properly
    return await provision_langchain_model(prompt, model_id, "tools", **kwargs)


async def run_playground_agent(
    board: PlaygroundBoard, user_text: str
) -> AsyncGenerator[Dict[str, Any], None]:
    scope = await load_scope(board)
    panes = await board.get_panes()
    system = Prompter(prompt_template="playground/system").render(
        data={
            "board_name": board.name,
            "panes": [
                {"id": p.id, "title": p.title, "kind": p.kind, "size": len(p.content)}
                for p in panes
            ],
            "notebooks": [
                {"id": nb.id, "name": nb.name, "description": nb.description}
                for nb in scope.notebooks
            ],
            "all_notebooks": scope.everything,
        }
    )
    events: List[Dict[str, Any]] = []
    touched: List[str] = []
    tools = make_tools(board, scope, events, touched)
    by_name = {t.name: t for t in tools}

    yield {"type": "status", "label": "Thinking"}
    model = await provision_agent_model(board, system)
    llm = model.bind_tools(tools)
    capped = True
    # The router stores this turn before the agent runs; leave it out of the
    # history so the model does not see the same question twice.
    past = list(board.messages)
    if past and past[-1].get("role") == "user" and past[-1].get("content") == user_text:
        past = past[:-1]
    msgs: List[BaseMessage] = [
        SystemMessage(content=system),
        *history_messages(past),
        HumanMessage(content=user_text),
    ]

    reply = ""
    for _ in range(MAX_STEPS):
        try:
            ai = await llm.ainvoke(msgs)
        except Exception as e:
            # Some models cap output below AGENT_MAX_TOKENS and reject the
            # request outright: retry once with the provider's own default.
            if not capped or not rejects_max_tokens(e):
                raise
            logger.info(f"Playground model rejected max_tokens; retrying uncapped: {e}")
            capped = False
            model = await provision_agent_model(board, system, cap_output=False)
            llm = model.bind_tools(tools)
            ai = await llm.ainvoke(msgs)
        msgs.append(ai)
        calls = getattr(ai, "tool_calls", None) or []
        if not calls:
            reply = clean_thinking_content(extract_text_content(ai.content)).strip()
            meta = getattr(ai, "response_metadata", None) or {}
            reason = str(meta.get("finish_reason") or meta.get("done_reason") or "")
            if not reply and reason in TRUNCATED:
                reply = (
                    "The model hit its output limit before it finished. "
                    "Ask for something smaller, or choose a model with a larger output limit."
                )
            break
        for call in calls:
            name = call.get("name", "")
            args = call.get("args") or {}
            yield {"type": "status", "label": status_label(name, args)}
            fn = by_name.get(name)
            if fn is None:
                result = f"There is no tool called {name!r}."
            else:
                try:
                    result = str(await fn.ainvoke(args))
                except Exception as e:
                    logger.warning(f"Playground tool {name} failed: {e}")
                    result = f"The tool failed: {e}"
            msgs.append(
                ToolMessage(
                    content=result[:TOOL_RESULT_LIMIT],
                    tool_call_id=call.get("id") or name,
                )
            )
            while events:
                yield events.pop(0)
        yield {"type": "status", "label": "Thinking"}
    else:
        reply = (
            "I stopped after too many steps. What is on the board so far is kept; "
            "ask me to carry on."
        )

    if not reply:
        reply = "Done." if touched else "I couldn't produce a reply. Try asking again."
    yield {"type": "message", "content": reply, "panes": list(dict.fromkeys(touched))}
