"""embed_source must INSERT source_embedding records in bounded batches.

A single INSERT of thousands of records (each carrying a multi-thousand-float
vector) loses the SurrealDB websocket response; a 3.4 MB transcript produced
3,360 chunks and failed every attempt. See EMBEDDING_INSERT_BATCH.
"""

import math
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from commands import embedding_commands as ec


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "n_chunks", [1, ec.EMBEDDING_INSERT_BATCH, ec.EMBEDDING_INSERT_BATCH + 1, 3360]
)
async def test_embed_source_inserts_in_batches(n_chunks: int) -> None:
    chunks = [f"chunk {i}" for i in range(n_chunks)]
    vectors = [[float(i)] for i in range(n_chunks)]
    insert = AsyncMock(return_value=[])

    async def run_embed(input_data, kind, record_id, embed):
        extra, _note = await embed()
        return extra, 0.0, None

    with (
        patch.object(
            ec.Source,
            "get",
            new=AsyncMock(return_value=SimpleNamespace(full_text="x", asset=None)),
        ),
        patch.object(ec, "repo_query", new=AsyncMock(return_value=[])),
        patch.object(ec, "chunk_text", return_value=chunks),
        patch.object(ec, "generate_embeddings", new=AsyncMock(return_value=vectors)),
        patch.object(ec, "repo_insert", new=insert),
        patch.object(ec, "get_command_id", return_value="command:test"),
        patch.object(ec, "_embed_record", new=run_embed),
    ):
        out = await ec.embed_source_command(
            ec.EmbedSourceInput(source_id="source:test")
        )

    assert out.success and out.chunks_created == n_chunks
    assert insert.await_count == math.ceil(n_chunks / ec.EMBEDDING_INSERT_BATCH)
    batches = [call.args[1] for call in insert.await_args_list]
    assert all(len(b) <= ec.EMBEDDING_INSERT_BATCH for b in batches)
    assert all(call.args[0] == "source_embedding" for call in insert.await_args_list)
    # every chunk inserted exactly once, in order, paired with its own vector
    flat = [r for b in batches for r in b]
    assert [r["order"] for r in flat] == list(range(n_chunks))
    assert [r["content"] for r in flat] == chunks
    assert [r["embedding"] for r in flat] == vectors
