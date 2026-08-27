import os
from pathlib import Path

# ROOT DATA FOLDER
# Defaults to <repo root>/data resolved from this file (not the process cwd),
# so the API, the worker and ad-hoc scripts agree on the location regardless
# of where they were launched from. In the container this file lives at
# /app/open_notebook/config.py, so the default is /app/data - identical to
# the previous cwd-relative "./data" under WORKDIR /app.
DATA_FOLDER = os.environ.get("OPEN_NOTEBOOK_DATA_DIR", "").strip() or str(
    Path(__file__).resolve().parents[1] / "data"
)

# LANGGRAPH CHECKPOINT FILE
sqlite_folder = f"{DATA_FOLDER}/sqlite-db"
LANGGRAPH_CHECKPOINT_FILE = f"{sqlite_folder}/checkpoints.sqlite"

# UPLOADS FOLDER
UPLOADS_FOLDER = f"{DATA_FOLDER}/uploads"

# PODCASTS FOLDER
# Matches the root that build_episode_output_dir() (commands/podcast_commands.py)
# creates episode directories under when called with DATA_FOLDER in production.
PODCASTS_FOLDER = f"{DATA_FOLDER}/podcasts"

# TIKTOKEN CACHE FOLDER
# Reads TIKTOKEN_CACHE_DIR from the environment so Docker can redirect the cache
# to a path outside /data/ (which is typically volume-mounted and would hide the
# pre-baked encoding baked into the image at build time).
TIKTOKEN_CACHE_DIR = (
    os.environ.get("TIKTOKEN_CACHE_DIR", "").strip() or f"{DATA_FOLDER}/tiktoken-cache"
)

DATA_DIRS = (sqlite_folder, UPLOADS_FOLDER, PODCASTS_FOLDER, TIKTOKEN_CACHE_DIR)


def ensure_data_dirs() -> None:
    """Create the data directories.

    Called explicitly by the process entry points (API lifespan, worker
    package import) instead of at import time, so importing configuration
    never writes to the filesystem (tests, tooling, type checkers).
    """
    for folder in DATA_DIRS:
        os.makedirs(folder, exist_ok=True)
