"""
Validation for the ``content_state`` dict that drives source ingestion.

``content_state`` tells the source graph *what* to extract: an uploaded file
(``file_path``), a remote URL (``url``) or inline text (``content``), plus the
``delete_source`` flag that removes the uploaded file after extraction.

Every entry point that can reach the graph - the sources router, the retry
endpoint and the ``process_source`` background command itself - must run its
input through :func:`validate_content_state`, so the LFI/SSRF guards cannot be
bypassed by submitting the job through a different door (see the generic
``POST /api/commands/jobs`` endpoint).

Raises ``ValueError`` on any violation. ``ValueError`` is in the command retry
``stop_on`` list, so a rejected job fails immediately instead of retrying.
"""

import os
from pathlib import Path
from typing import Any, Mapping

from open_notebook.config import UPLOADS_FOLDER
from open_notebook.utils.url_validation import validate_url

ALLOWED_KEYS = frozenset({"file_path", "url", "content", "delete_source"})


def _uploads_root() -> Path:
    # Read at call time so tests (and operators) can override UPLOADS_FOLDER.
    return Path(UPLOADS_FOLDER).resolve()


def is_inside_uploads(file_path: str) -> bool:
    """True if ``file_path`` resolves to a file strictly under UPLOADS_FOLDER.

    Same resolve()+``startswith(root + os.sep)`` containment check that
    ``generate_unique_filename`` applies when reserving an upload path.
    """
    root = _uploads_root()
    resolved = Path(file_path).resolve()
    return str(resolved).startswith(str(root) + os.sep)


async def validate_content_state(content_state: Any) -> dict[str, Any]:
    """Validate and normalize a ``content_state`` mapping.

    Rules:
    - must be a mapping with only the keys in :data:`ALLOWED_KEYS`
    - ``file_path`` must resolve under ``UPLOADS_FOLDER``
    - ``url`` must pass :func:`validate_url` (scheme + SSRF guard)
    - ``content`` must be a string
    - ``delete_source`` may only be truthy when ``file_path`` is set (and
      therefore inside the uploads directory)
    - exactly one of ``file_path`` / ``url`` / ``content`` must be provided

    Returns a new dict containing only the non-``None`` entries, with
    ``file_path`` normalized to its resolved absolute form.
    """
    if not isinstance(content_state, Mapping):
        raise ValueError("content_state must be an object")

    unknown = set(content_state.keys()) - ALLOWED_KEYS
    if unknown:
        raise ValueError(
            f"Unknown content_state field(s): {', '.join(sorted(map(str, unknown)))}"
        )

    cleaned: dict[str, Any] = {k: v for k, v in content_state.items() if v is not None}

    file_path = cleaned.get("file_path")
    url = cleaned.get("url")
    content = cleaned.get("content")

    provided = [
        name
        for name, value in (
            ("file_path", file_path),
            ("url", url),
            ("content", content),
        )
        if value not in (None, "")
    ]
    if len(provided) != 1:
        raise ValueError(
            "content_state must contain exactly one of file_path, url or content"
        )

    if file_path is not None:
        if not isinstance(file_path, str) or not file_path:
            raise ValueError("file_path must be a non-empty string")
        if not is_inside_uploads(file_path):
            raise ValueError("Invalid file path: must be within the uploads directory")
        cleaned["file_path"] = str(Path(file_path).resolve())

    if url is not None:
        if not isinstance(url, str) or not url:
            raise ValueError("url must be a non-empty string")
        # Raises ValueError for bad schemes, malformed URLs and blocked
        # (link-local / cloud-metadata) addresses.
        await validate_url(url, "source", purpose="source")

    if content is not None and not isinstance(content, str):
        raise ValueError("content must be a string")

    delete_source = cleaned.get("delete_source", False)
    if not isinstance(delete_source, bool):
        raise ValueError("delete_source must be a boolean")
    if delete_source and file_path is None:
        raise ValueError(
            "delete_source is only allowed for files inside the uploads directory"
        )

    return cleaned
