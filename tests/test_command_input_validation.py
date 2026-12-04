"""
ON-01: the LFI/SSRF guards for source ingestion must apply on every entry
point, not only in the sources router.

- ``validate_content_state`` (open_notebook/utils/content_state.py) is what
  the sources router applies to API input: file_path must be inside
  UPLOADS_FOLDER, url must pass validate_url, delete_source needs a contained
  file_path, unknown keys are rejected.
- ``process_source_command`` relies on the guard inside the source graph
  (open_notebook/graphs/source.py), which rejects a hostile job with
  ValueError (in the command's ``stop_on``) before any file is read.
- ``POST /api/commands/jobs`` (generic submission) is gone.
- ``GET /api/commands/registry/debug`` is gone.
"""

from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from open_notebook.utils import content_state as cs
from open_notebook.utils.content_state import validate_content_state


@pytest.fixture
def uploads(tmp_path, monkeypatch):
    root = tmp_path / "uploads"
    root.mkdir()
    monkeypatch.setattr(cs, "UPLOADS_FOLDER", str(root))
    return root


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


class TestValidateContentState:
    @pytest.mark.asyncio
    async def test_file_inside_uploads_is_accepted_and_normalized(self, uploads):
        f = uploads / "doc.pdf"
        f.write_bytes(b"x")
        result = await validate_content_state(
            {"file_path": str(uploads / "." / "doc.pdf"), "delete_source": True}
        )
        assert result == {"file_path": str(f.resolve()), "delete_source": True}

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "bad_path",
        [
            "/etc/hostname",
            "../secret.txt",
            "{root}/../outside.txt",
            "{root}_evil/x.txt",
        ],
    )
    async def test_file_outside_uploads_is_rejected(self, uploads, bad_path):
        path = bad_path.format(root=uploads)
        with pytest.raises(ValueError, match="uploads directory"):
            await validate_content_state({"file_path": path})

    @pytest.mark.asyncio
    async def test_uploads_root_itself_is_rejected(self, uploads):
        with pytest.raises(ValueError):
            await validate_content_state({"file_path": str(uploads)})

    @pytest.mark.asyncio
    async def test_symlink_escaping_uploads_is_rejected(self, uploads, tmp_path):
        outside = tmp_path / "outside.txt"
        outside.write_text("secret")
        link = uploads / "link.txt"
        link.symlink_to(outside)
        with pytest.raises(ValueError, match="uploads directory"):
            await validate_content_state({"file_path": str(link)})

    @pytest.mark.asyncio
    async def test_delete_source_without_file_path_is_rejected(self, uploads):
        with pytest.raises(ValueError, match="delete_source"):
            await validate_content_state(
                {"url": "https://example.com", "delete_source": True}
            )
        with pytest.raises(ValueError, match="delete_source"):
            await validate_content_state({"content": "text", "delete_source": True})

    @pytest.mark.asyncio
    async def test_delete_source_must_be_bool(self, uploads):
        f = uploads / "a.txt"
        f.write_text("a")
        with pytest.raises(ValueError, match="delete_source"):
            await validate_content_state({"file_path": str(f), "delete_source": "yes"})

    @pytest.mark.asyncio
    async def test_unknown_keys_are_rejected(self, uploads):
        with pytest.raises(ValueError, match="Unknown content_state field"):
            await validate_content_state({"content": "x", "engine": "shell"})

    @pytest.mark.asyncio
    async def test_non_mapping_is_rejected(self):
        with pytest.raises(ValueError):
            await validate_content_state(["file_path"])

    @pytest.mark.asyncio
    async def test_exactly_one_content_source_required(self, uploads):
        with pytest.raises(ValueError, match="exactly one"):
            await validate_content_state({})
        with pytest.raises(ValueError, match="exactly one"):
            await validate_content_state({"url": "https://example.com", "content": "x"})

    @pytest.mark.asyncio
    async def test_none_values_are_ignored(self, uploads):
        with patch.object(cs, "validate_url", new=AsyncMock()) as mock_validate:
            result = await validate_content_state(
                {"url": "https://example.com", "file_path": None}
            )
        assert result == {"url": "https://example.com"}
        mock_validate.assert_awaited_once_with(
            "https://example.com", "source", purpose="source"
        )

    @pytest.mark.asyncio
    async def test_url_goes_through_validate_url(self, uploads):
        # Link-local metadata address - blocked by validate_url without DNS.
        with pytest.raises(ValueError):
            await validate_content_state(
                {"url": "http://169.254.169.254/latest/meta-data"}
            )
        with pytest.raises(ValueError):
            await validate_content_state({"url": "file:///etc/passwd"})

    @pytest.mark.asyncio
    async def test_content_must_be_string(self):
        with pytest.raises(ValueError, match="content must be a string"):
            await validate_content_state({"content": 42})


class TestProcessSourceCommandRejectsHostileInput:
    @pytest.mark.asyncio
    async def test_hostile_file_path_fails_without_reading_the_file(self, uploads):
        from types import SimpleNamespace

        from commands.source_commands import (
            SourceProcessingInput,
            process_source_command,
        )

        source = SimpleNamespace(id="source:abc", command=None, save=AsyncMock())
        with (
            patch(
                "commands.source_commands.Source.get",
                new=AsyncMock(return_value=source),
            ),
            patch("commands.source_commands.repo_query", new=AsyncMock()),
            patch(
                "open_notebook.graphs.source.extract_content", new=AsyncMock()
            ) as extract,
            patch("open_notebook.graphs.source.os.unlink") as unlink,
        ):
            with pytest.raises(ValueError, match="uploads directory"):
                await process_source_command(
                    SourceProcessingInput(
                        source_id="source:abc",
                        content_state={
                            "file_path": "/etc/hostname",
                            "delete_source": True,
                        },
                        notebook_ids=[],
                        transformations=[],
                        embed=False,
                    )
                )
        extract.assert_not_awaited()
        unlink.assert_not_called()

    def test_value_error_is_in_stop_on(self):
        from surreal_commands import registry

        import commands.source_commands  # noqa: F401
        from open_notebook.exceptions import InvalidInputError, NotFoundError

        item = registry.get_command("open_notebook", "process_source")
        assert item is not None
        stop_on = set(item.retry_config.stop_on)
        assert {ValueError, NotFoundError, InvalidInputError} <= stop_on


class TestGenericJobEndpoint:
    def test_generic_submission_endpoint_is_gone(self, client):
        response = client.post(
            "/api/commands/jobs",
            json={"app": "open_notebook", "command": "generate_podcast", "input": {}},
        )
        assert response.status_code == 405

    def test_debug_registry_endpoint_is_gone(self, client):
        assert client.get("/api/commands/registry/debug").status_code == 404
