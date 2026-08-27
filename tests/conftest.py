"""
Pytest configuration file.

This file ensures that the project root is in the Python path,
allowing tests to import from the api and open_notebook modules.

The developer's ``.env`` is deliberately NOT loaded here: tests must not
depend on (or leak) real local secrets, database hosts or provider keys.
Tests that need a specific environment set it explicitly with
``monkeypatch.setenv``.
"""

import os
import sys
from pathlib import Path

# Ensure password auth is disabled for tests BEFORE any imports
# The PasswordAuthMiddleware skips auth when this env var is not set
# Set to empty string instead of deleting to prevent it from being reloaded
os.environ["OPEN_NOTEBOOK_PASSWORD"] = ""
# A stray *_FILE from the shell would make the middleware fail closed and
# break every API test.
os.environ.pop("OPEN_NOTEBOOK_PASSWORD_FILE", None)

# Add the project root to the Python path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

# Several dependencies (surreal_commands, content_core, moviepy) call
# ``load_dotenv()`` at import time with no path. python-dotenv then walks UP
# the directory tree and would load a ``.env`` from a parent directory - e.g. a
# deployment wrapper repo - into the test process. Pin dotenv to this
# project's own ``.env`` (which is normally absent) so tests only ever see
# what they set themselves. Done before any import that could trigger it.
import dotenv  # noqa: E402
import dotenv.main as _dotenv_main  # noqa: E402

_PROJECT_DOTENV = str(project_root / ".env")
_orig_load_dotenv = _dotenv_main.load_dotenv


def _project_only_find_dotenv(*_args, **_kwargs) -> str:
    return _PROJECT_DOTENV if os.path.exists(_PROJECT_DOTENV) else ""


def _project_only_load_dotenv(dotenv_path=None, *args, **kwargs):
    return _orig_load_dotenv(dotenv_path or _PROJECT_DOTENV, *args, **kwargs)


for _mod in (dotenv, _dotenv_main):
    _mod.find_dotenv = _project_only_find_dotenv  # type: ignore[attr-defined]
    _mod.load_dotenv = _project_only_load_dotenv  # type: ignore[attr-defined]
