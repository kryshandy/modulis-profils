"""Hardening tests for staff 2FA lockout across IPs, pending_device lock, and staff_view."""

from __future__ import annotations

from unittest import mock

import pytest
from django.core.cache import cache
from django.db import connection
from django.test import Client
from django.urls import reverse
from django_otp.plugins.otp_totp.models import TOTPDevice

from apps.accounts.models import User
from apps.platform.models import AuditLog
from apps.security import services

from .test_two_factor import PASSWORD, enrolled, make_staff, password_login, totp

pytestmark = [pytest.mark.django_db, pytest.mark.real_2fa]


class TestGlobalUser2FALockout:
    def test_rotating_ips_cannot_bypass_five_attempt_lockout(self, client):
        user = make_staff("+237699000501")
        device = enrolled(user)
        password_login(client, user)
        url = reverse("admin:security_2fa_verify")

        for ip in ("10.0.0.1", "10.0.0.1", "10.0.0.1", "10.0.0.2", "10.0.0.2"):
            resp = client.post(url, {"code": "000000"}, REMOTE_ADDR=ip)
            assert resp.status_code == 200

        device.throttling_failure_count = 0
        device.save(update_fields=["throttling_failure_count"])

        locked = client.post(url, {"code": totp(device.bin_key)}, REMOTE_ADDR="10.0.0.3")
        assert locked.status_code == 429
        assert AuditLog.objects.filter(action="2fa.locked").count() == 1
        assert AuditLog.objects.filter(action="2fa.verify_failed").count() == 5

        # Subsequent attempt from yet another IP remains locked and does not duplicate 2fa.locked.
        still_locked = client.post(url, {"code": totp(device.bin_key)}, REMOTE_ADDR="10.0.0.4")
        assert still_locked.status_code == 429
        assert AuditLog.objects.filter(action="2fa.locked").count() == 1

    def test_successful_verification_clears_global_and_ip_counters(self, client):
        user = make_staff("+237699000502")
        device = enrolled(user)
        password_login(client, user)
        url = reverse("admin:security_2fa_verify")

        for _ in range(3):
            assert client.post(url, {"code": "000000"}, REMOTE_ADDR="10.0.1.1").status_code == 200

        assert cache.get(services._user_attempts_key(user)) == 3
        device.throttling_failure_count = 0  # isolate our limiter from django-otp's own backoff
        device.save(update_fields=["throttling_failure_count"])
        response = client.post(url, {"code": totp(device.bin_key)}, REMOTE_ADDR="10.0.1.2")
        assert response.status_code == 302
        assert cache.get(services._user_attempts_key(user)) is None

    def test_enroll_also_enforces_global_user_lockout_across_ips(self, client):
        user = make_staff("+237699000503")
        password_login(client, user)
        url = reverse("admin:security_2fa_enroll")
        assert client.get(url).status_code == 200
        device = TOTPDevice.objects.get(user=user, confirmed=False)

        for ip in ("10.1.0.1", "10.1.0.1", "10.1.0.1", "10.1.0.2", "10.1.0.2"):
            assert client.post(url, {"code": "000000"}, REMOTE_ADDR=ip).status_code == 200

        locked = client.post(url, {"code": totp(device.bin_key)}, REMOTE_ADDR="10.1.0.3")
        assert locked.status_code == 429
        assert AuditLog.objects.filter(action="2fa.locked").count() == 1


class TestPendingDeviceConcurrencyGuard:
    def test_pending_device_uses_atomic_user_row_lock_and_never_duplicates(self, client):
        user = make_staff("+237699000510")
        qs_class = User.objects.all().__class__
        seen_in_atomic: list[bool] = []
        real_select_for_update = qs_class.select_for_update

        def spy_select_for_update(self, *args, **kwargs):
            if self.model is User:
                seen_in_atomic.append(connection.in_atomic_block)
            return real_select_for_update(self, *args, **kwargs)

        with mock.patch.object(qs_class, "select_for_update", spy_select_for_update):
            first = services.pending_device(user)
            second = services.pending_device(user)

        assert seen_in_atomic and all(seen_in_atomic)
        assert first.pk == second.pk
        assert TOTPDevice.objects.filter(user=user, confirmed=False).count() == 1


class TestStaffViewSuperuserAlignment:
    def test_superuser_without_is_staff_can_enroll_and_verify_without_redirect_loop(self, client):
        user = User.objects.create_user("+237699000520", PASSWORD, is_superuser=True, is_staff=False, is_active=True)
        client.force_login(user)

        index_resp = client.get(reverse("admin:index"))
        assert index_resp.status_code == 302
        assert index_resp["Location"].startswith(reverse("admin:security_2fa_enroll"))

        enroll_page = client.get(reverse("admin:security_2fa_enroll"))
        assert enroll_page.status_code == 200

        device = TOTPDevice.objects.get(user=user, confirmed=False)
        confirm_resp = client.post(reverse("admin:security_2fa_enroll"), {"code": totp(device.bin_key)})
        assert confirm_resp.status_code == 302
        assert confirm_resp["Location"].startswith(reverse("admin:security_2fa_backup_codes"))
        assert client.get(reverse("admin:security_2fa_backup_codes")).status_code == 200

        # New session without 2FA verification: verify page is accessible (no redirect loop to login).
        other_client = Client()
        other_client.force_login(user)
        verify_redirect = other_client.get(reverse("admin:index"))
        assert verify_redirect.status_code == 302
        assert verify_redirect["Location"].startswith(reverse("admin:security_2fa_verify"))

        verify_page = other_client.get(reverse("admin:security_2fa_verify"))
        assert verify_page.status_code == 200

        # Wait or verify with backup code (avoids same-step TOTP replay check).
        backup_code = user.staticdevice_set.get().token_set.first().token
        verified = other_client.post(reverse("admin:security_2fa_verify"), {"code": backup_code})
        assert verified.status_code == 302
        assert other_client.get(reverse("admin:security_2fa_overview")).status_code == 200
        # No redirect loop back to 2FA (admin:index rejects is_staff=False cleanly to login).
        after = other_client.get(reverse("admin:index"))
        assert after.status_code == 302
        assert after["Location"].startswith(reverse("admin:login"))

    def test_inactive_superuser_is_redirected_to_login(self, client):
        user = User.objects.create_user("+237699000521", PASSWORD, is_superuser=True, is_staff=False, is_active=False)
        client.force_login(user)
        resp = client.get(reverse("admin:security_2fa_enroll"))
        assert resp.status_code == 302
        assert resp["Location"].startswith(reverse("admin:login"))
