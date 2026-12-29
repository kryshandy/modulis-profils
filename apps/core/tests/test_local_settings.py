"""Regression tests for host-local settings (config.settings.local vs config.settings.dev)."""

from __future__ import annotations

import importlib
import os
import sys
import warnings
from pathlib import Path

DOCKER_ENV = {
    "DJANGO_SECRET_KEY": "test-local-settings-secret-key-0000000000",
    "DATABASE_URL": "postgres://modulis:modulis@db:5432/modulis_profils",
    "CACHE_URL": "rediscache://redis:6379/0",
    "REDIS_URL": "redis://redis:6379/1",
    "HUEY_CLASS": "huey.RedisHuey",
}

_CLEARED_ENV = (
    "DJANGO_SETTINGS_MODULE",
    "LOCAL_DATABASE_URL",
    "LOCAL_CACHE_URL",
    "LOCAL_MEDIA_ROOT",
    "HUEY_IMMEDIATE",
    "CONTAINER",
)

_SETTINGS_MODULES = (
    "config.settings.base",
    "config.settings.dev",
    "config.settings.local",
)


def _load_settings(monkeypatch, module_name: str, **overrides: str):
    for key in _CLEARED_ENV:
        monkeypatch.delenv(key, raising=False)
    for key, value in {**DOCKER_ENV, **overrides}.items():
        monkeypatch.setenv(key, value)

    saved = {name: sys.modules.get(name) for name in _SETTINGS_MODULES}
    for name in _SETTINGS_MODULES:
        sys.modules.pop(name, None)

    try:
        return importlib.import_module(module_name)
    finally:
        for name, mod in saved.items():
            if mod is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = mod


def test_local_settings_ignores_docker_db_and_redis_env_vars(monkeypatch):
    local = _load_settings(monkeypatch, "config.settings.local")

    db = local.DATABASES["default"]
    assert db["ENGINE"] == "django.db.backends.sqlite3"
    assert Path(db["NAME"]) == local.BASE_DIR / "db.sqlite3"
    assert db["ATOMIC_REQUESTS"] is True
    assert db["OPTIONS"]["timeout"] == 20
    assert "PRAGMA journal_mode=WAL" in db["OPTIONS"]["init_command"]

    cache = local.CACHES["default"]
    assert cache["BACKEND"] == "django.core.cache.backends.locmem.LocMemCache"

    assert local.HUEY["huey_class"] == "huey.SqliteHuey"
    assert Path(local.HUEY["filename"]) == local.BASE_DIR / "huey.sqlite3"
    assert local.HUEY["immediate"] is True
    assert local.HUEY["utc"] is True
    assert local.STATIC_ROOT.is_dir()


def test_dev_settings_preserves_docker_db_and_redis_env_vars(monkeypatch):
    dev = _load_settings(monkeypatch, "config.settings.dev")

    db = dev.DATABASES["default"]
    assert db["ENGINE"] == "django.db.backends.postgresql"
    assert db["HOST"] == "db"
    assert db["NAME"] == "modulis_profils"

    cache = dev.CACHES["default"]
    assert cache["BACKEND"] == "django.core.cache.backends.redis.RedisCache"
    assert cache["LOCATION"] == "redis://redis:6379/0"

    assert dev.HUEY["huey_class"] == "huey.RedisHuey"
    assert dev.HUEY["url"] == "redis://redis:6379/1"


def test_local_settings_honors_explicit_local_overrides(monkeypatch, tmp_path):
    custom_media = tmp_path / "custom-media"
    local = _load_settings(
        monkeypatch,
        "config.settings.local",
        LOCAL_DATABASE_URL="sqlite:///:memory:",
        LOCAL_CACHE_URL="dummycache://",
        LOCAL_MEDIA_ROOT=str(custom_media),
        HUEY_IMMEDIATE="False",
    )

    assert local.DATABASES["default"]["ENGINE"] == "django.db.backends.sqlite3"
    assert local.DATABASES["default"]["NAME"] == ":memory:"
    assert local.DATABASES["default"]["ATOMIC_REQUESTS"] is True
    assert "OPTIONS" not in local.DATABASES["default"]
    assert local.CACHES["default"]["BACKEND"] == "django.core.cache.backends.dummy.DummyCache"
    assert local.HUEY["immediate"] is False
    assert custom_media == local.MEDIA_ROOT
    assert custom_media.is_dir()


def test_local_settings_falls_back_when_media_root_not_writable(monkeypatch, tmp_path):
    readonly = tmp_path / "ro-media"
    readonly.mkdir()
    readonly.chmod(0o555)
    real_access = os.access
    monkeypatch.setattr(
        os,
        "access",
        lambda path, mode: False if Path(path) == readonly else real_access(path, mode),
    )
    fallback_dir = Path(__file__).resolve().parents[3] / ".local-media"
    existed = fallback_dir.exists()
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            local = _load_settings(
                monkeypatch,
                "config.settings.local",
                LOCAL_MEDIA_ROOT=str(readonly),
            )
        assert local.MEDIA_ROOT == local.BASE_DIR / ".local-media"
        assert local.MEDIA_ROOT.is_dir()
        assert any("not writable" in str(item.message) for item in caught)
    finally:
        readonly.chmod(0o755)
        if not existed and fallback_dir.exists():
            fallback_dir.rmdir()


def test_manage_default_settings_module(monkeypatch):
    import manage

    monkeypatch.delenv("CONTAINER", raising=False)
    real_exists = Path.exists
    monkeypatch.setattr(Path, "exists", lambda self: False if str(self) == "/.dockerenv" else real_exists(self))
    assert manage.default_settings_module() == "config.settings.local"

    monkeypatch.setenv("CONTAINER", "1")
    assert manage.default_settings_module() == "config.settings.dev"
