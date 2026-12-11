"""Bare Django settings for the test run."""

import tempfile
from pathlib import Path

SECRET_KEY = "test-only"  # noqa: S105
DEBUG = False
USE_TZ = True
INSTALLED_APPS = ["launch_watch"]
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
        # A file database, so the parallel-claim test uses real separate connections.
        "TEST": {"NAME": str(Path(tempfile.gettempdir()) / "launch_watch_test.sqlite3")},
        "OPTIONS": {"timeout": 30},
    }
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
