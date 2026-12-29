"""Host-local development settings without Docker (SQLite, LocMemCache, immediate Huey).

Inherits from ``dev`` and overrides Docker service hostnames (``db``, ``redis``)
and container-owned directories that `.env` or Docker Compose volumes may leave behind.
"""

from __future__ import annotations

import os
import tempfile
import warnings
from pathlib import Path

from .base import BASE_DIR, env
from .base import MEDIA_ROOT as _BASE_MEDIA_ROOT
from .base import STATIC_ROOT as _BASE_STATIC_ROOT
from .dev import *  # noqa: F403

DATABASES = {
    "default": env.db("LOCAL_DATABASE_URL", default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}"),
}
DATABASES["default"]["ATOMIC_REQUESTS"] = True
if DATABASES["default"]["ENGINE"].endswith("sqlite3") and DATABASES["default"]["NAME"] != ":memory:":
    DATABASES["default"]["OPTIONS"] = {
        **DATABASES["default"].get("OPTIONS", {}),
        "timeout": 20,
        "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;",
    }

CACHES = {
    "default": env.cache("LOCAL_CACHE_URL", default="locmemcache://modulis"),
}

HUEY = {
    "huey_class": "huey.SqliteHuey",
    "name": "modulis",
    "filename": str(BASE_DIR / "huey.sqlite3"),
    "immediate": env.bool("HUEY_IMMEDIATE", default=True),
    "utc": True,
}


def _ensure_writable_dir(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    return os.access(path, os.W_OK | os.X_OK)


_requested_media = Path(env("LOCAL_MEDIA_ROOT", default=str(_BASE_MEDIA_ROOT)))
if _ensure_writable_dir(_requested_media):
    MEDIA_ROOT = _requested_media
else:
    MEDIA_ROOT = BASE_DIR / ".local-media"
    MEDIA_ROOT.mkdir(parents=True, exist_ok=True)
    warnings.warn(
        f"MEDIA_ROOT ({_requested_media}) is not writable by the current user; using {MEDIA_ROOT}.",
        RuntimeWarning,
        stacklevel=2,
    )

_requested_static = Path(_BASE_STATIC_ROOT)
if _requested_static.is_dir():
    STATIC_ROOT = _requested_static
else:
    STATIC_ROOT = Path(tempfile.gettempdir()) / "modulis-local-staticfiles"
    STATIC_ROOT.mkdir(parents=True, exist_ok=True)
