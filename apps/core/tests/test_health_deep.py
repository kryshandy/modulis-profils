"""Tests for /healthz readiness checks (DB, cache, non-leaky errors, staff ?deep=1, worker healthcheck)."""

import json
import re
from pathlib import Path
from unittest import mock

import pytest
from django.conf import settings
from django.core.cache import cache

from apps.platform import services
from tests.factories import UserFactory

pytestmark = pytest.mark.django_db


def test_healthz_ok_minimal_and_noindex(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.content == b"ok"
    assert response["Content-Type"].startswith("text/plain")
    assert response["X-Robots-Tag"] == "noindex"
    assert "no-store" in response["Cache-Control"]


def test_healthz_returns_503_when_db_down_without_leaking(client):
    with mock.patch("django.db.connection.cursor", side_effect=RuntimeError("postgres://user:secret@db:5432")):
        response = client.get("/healthz")
    assert response.status_code == 503
    assert response.content == b"unavailable"
    assert response["X-Robots-Tag"] == "noindex"
    assert b"secret" not in response.content
    assert b"postgres" not in response.content


def test_healthz_returns_503_when_cache_down_without_leaking(client):
    with mock.patch("django.core.cache.cache.set", side_effect=ConnectionError("redis://:s3cr3t@redis:6379/0")):
        response = client.get("/healthz")
    assert response.status_code == 503
    assert response.content == b"unavailable"
    assert response["X-Robots-Tag"] == "noindex"
    assert b"s3cr3t" not in response.content
    assert b"redis" not in response.content


def test_healthz_returns_503_when_cache_readback_mismatches(client):
    with mock.patch("django.core.cache.cache.get", return_value=None):
        response = client.get("/healthz")
    assert response.status_code == 503
    assert response.content == b"unavailable"


def test_healthz_deep_ignored_for_anonymous_and_non_staff(client):
    anon = client.get("/healthz?deep=1")
    assert anon.status_code == 200
    assert anon.content == b"ok"
    assert b"worker" not in anon.content

    pro = UserFactory(is_staff=False)
    client.force_login(pro)
    pro_resp = client.get("/healthz?deep=1")
    assert pro_resp.status_code == 200
    assert pro_resp.content == b"ok"
    assert b"worker" not in pro_resp.content


def test_healthz_deep_inactive_staff_gets_minimal_response(client):
    inactive_staff = UserFactory(is_staff=True, is_active=False)
    client.force_login(inactive_staff)
    response = client.get("/healthz?deep=1")
    assert response.status_code == 200
    assert response.content == b"ok"


def test_healthz_deep_staff_with_healthy_heartbeat(client):
    staff = UserFactory(is_staff=True)
    client.force_login(staff)
    services.record_heartbeat()

    response = client.get("/healthz?deep=1")
    assert response.status_code == 200
    assert response["X-Robots-Tag"] == "noindex"
    data = json.loads(response.content)
    assert data["status"] == "ok"
    assert data["checks"] == {"db": "ok", "cache": "ok", "worker": "ok"}
    assert data["worker_heartbeat_age_seconds"] >= 0


def test_healthz_deep_staff_degraded_when_heartbeat_missing(client):
    staff = UserFactory(is_staff=True)
    client.force_login(staff)
    cache.delete(services.HEARTBEAT_KEY)

    response = client.get("/healthz?deep=1")
    assert response.status_code == 200
    data = json.loads(response.content)
    assert data["status"] == "degraded"
    assert data["checks"] == {"db": "ok", "cache": "ok", "worker": "warn"}
    assert "worker_heartbeat_age_seconds" not in data


def test_healthz_deep_staff_503_when_heartbeat_late(client):
    import time

    staff = UserFactory(is_staff=True)
    client.force_login(staff)
    cache.set(services.HEARTBEAT_KEY, time.time() - (services.HEARTBEAT_LATE_SECONDS + 30), 3600)

    response = client.get("/healthz?deep=1")
    assert response.status_code == 503
    data = json.loads(response.content)
    assert data["status"] == "unavailable"
    assert data["checks"]["worker"] == "error"


def test_healthz_deep_staff_503_when_cache_down_does_not_crash_or_leak(client):
    staff = UserFactory(is_staff=True)
    client.force_login(staff)

    with mock.patch("django.core.cache.cache.set", side_effect=ConnectionError("redis://:s3cr3t@redis:6379/0")):
        response = client.get("/healthz?deep=1")
    assert response.status_code == 503
    assert b"s3cr3t" not in response.content
    data = json.loads(response.content)
    assert data["status"] == "unavailable"
    assert data["checks"]["db"] == "ok"
    assert data["checks"]["cache"] == "error"
    assert data["checks"]["worker"] == "error"


def test_healthz_deep_staff_503_when_db_down_without_crashing(client):
    staff = UserFactory(is_staff=True)
    client.force_login(staff)

    with mock.patch("django.db.connection.cursor", side_effect=RuntimeError("postgres://user:secret@db:5432")):
        response = client.get("/healthz?deep=1")
    assert response.status_code == 503
    assert response.content == b"unavailable"
    assert b"secret" not in response.content


def test_compose_worker_has_huey_healthcheck():
    content = (Path(settings.BASE_DIR) / "compose.yaml").read_text(encoding="utf-8")
    worker_block = re.search(r"(?ms)^  worker:\n(.*?)(?=^  \w+:|^\w+:|\Z)", content).group(1)
    assert "healthcheck:" in worker_block
    assert "run_huey" in worker_block
    assert "heartbeat_age" in worker_block
    assert "start_period:" in worker_block


def test_healthz_deep_superuser_without_is_staff_gets_details(client):
    """Same staff rule as the control centre (apps.security.views.staff_view)."""
    superuser = UserFactory(is_staff=False, is_superuser=True)
    client.force_login(superuser)
    services.record_heartbeat()

    data = client.get("/healthz?deep=1").json()

    assert data["checks"]["worker"] == "ok"
