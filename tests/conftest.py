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
