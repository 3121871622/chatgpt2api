"""Test bootstrap: isolate the application database from the working tree."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

_SESSION_DIR = Path(tempfile.mkdtemp(prefix="qingmeng-tests-"))
_DB_PATH = (_SESSION_DIR / "app.db").as_posix()

os.environ.setdefault("QINGMENG_AUTH_KEY", "test-auth-key")
# The config store and the storage factory are process-wide singletons, so the
# database location has to be chosen before any service module is imported.
os.environ["DATABASE_URL"] = f"sqlite:///{_DB_PATH}"
os.environ["QINGMENG_DATA_DIR"] = _SESSION_DIR.as_posix()
