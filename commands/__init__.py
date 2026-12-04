"""Surreal-commands integration for Open Notebook"""

# The worker starts via `surreal-commands-worker --import-modules commands`,
# so this package is imported before the worker connects to SurrealDB. Inject
# the internal DB hosts into no_proxy first so the DB websocket is never
# tunnelled through a configured HTTP proxy (issue #1160).
from open_notebook.config import ensure_data_dirs
from open_notebook.utils.proxy import ensure_internal_no_proxy

ensure_internal_no_proxy()
# Uploads/podcasts/sqlite folders are created lazily (not on config import);
# the worker writes podcast audio and deletes uploads, so create them here.
ensure_data_dirs()

# The worker's surreal-commands connection must use the same namespace and
# database as Open Notebook, defaults included (#1466).
from open_notebook.database.repository import apply_database_defaults

apply_database_defaults()

from .embedding_commands import (
    embed_insight_command,
    embed_note_command,
    embed_source_command,
    rebuild_embeddings_command,
)
from .podcast_commands import generate_podcast_command
from .source_commands import process_source_command

__all__ = [
    # Embedding commands
    "embed_note_command",
    "embed_insight_command",
    "embed_source_command",
    "rebuild_embeddings_command",
    # Other commands
    "generate_podcast_command",
    "process_source_command",
]

# Jobs left in status='running' by a killed worker would otherwise never run
# again (the worker only drains 'new' on startup). Runs after every command
# module above has registered, so a requeued job never meets a partial
# registry. No-op outside the worker.
from .requeue import requeue_on_worker_start  # noqa: E402

requeue_on_worker_start()
