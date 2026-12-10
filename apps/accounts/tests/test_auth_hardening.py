"""Hardening tests for OTP, Firebase replay protection, IP lock, queue expiry, and erasure."""

from __future__ import annotations

from datetime import timedelta
from unittest import mock

import pytest
from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.test import Client
from django.urls import reverse

from apps.accounts import services
from apps.accounts.models import OTPChallenge, User
from apps.platform.models import AuditLog
from tests.factories import UserFactory

from .otp_helpers import FirebaseKeys, configure_firebase

pytestmark = pytest.mark.django_db

PHONE = "+237690000300"


@pytest.fixture
def keys(settings, monkeypatch):
    configure_firebase(settings)
    k = FirebaseKeys()
    k.install(monkeypatch)
    return k


class TestFirebaseAuthTimeHardening:
    def test_rejects_token_predating_challenge_after_cache_eviction(self, keys):
        c1 = services.request_otp(PHONE, "login", channel="firebase_sms")
        t1 = keys.token(PHONE, auth_time=int(c1.created_at.timestamp()))
        assert services.verify_firebase_token(t1, PHONE, "login") == PHONE

        # Simulate Redis eviction / restart losing FIREBASE_USED_KEY.
        cache.clear()

        c2 = services.request_otp(PHONE, "login", channel="firebase_sms")
        # Ensure c2 was created strictly after t1's auth_time without sleeping.
        OTPChallenge.objects.filter(pk=c2.pk).update(created_at=c1.created_at + timedelta(seconds=5))

        with pytest.raises(services.InvalidCode):
            services.verify_firebase_token(t1, PHONE, "login")
        c2.refresh_from_db()
        assert c2.consumed_at is None

    def test_rejects_token_whose_auth_time_predates_challenge_directly(self, keys):
        challenge = services.request_otp(PHONE, "login", channel="firebase_sms")
        older_auth_time = int(challenge.created_at.timestamp()) - 10
        token = keys.token(PHONE, auth_time=older_auth_time)

        with pytest.raises(services.InvalidCode):
            services.verify_firebase_token(token, PHONE, "login")
        challenge.refresh_from_db()
        assert challenge.consumed_at is None

    def test_accepts_token_matching_challenge_timestamp(self, keys):
        challenge = services.request_otp(PHONE, "login", channel="firebase_sms")
        token = keys.token(PHONE, auth_time=int(challenge.created_at.timestamp()))

        assert services.verify_firebase_token(token, PHONE, "login") == PHONE
        challenge.refresh_from_db()
        assert challenge.consumed_at is not None


class TestRequestOtpIpLock:
    def test_ip_lock_blocks_concurrent_request_for_another_phone_without_releasing_lock(self):
        ip_lock_key = "otp-send-lock:ip:shared-ip"
        assert cache.add(ip_lock_key, 1, timeout=5)

        with pytest.raises(services.TooManyRequests):
            services.request_otp("+237690000301", "login", ip_hash="shared-ip")

        # Crucial: the rejected request must NOT delete the lock owned by the in-flight request.
        assert cache.get(ip_lock_key) == 1
        assert not OTPChallenge.objects.filter(phone="+237690000301").exists()

    def test_locks_are_held_until_commit_then_released(self, settings, django_capture_on_commit_callbacks):
        settings.OTP_MAX_SENDS_PER_IP_PER_HOUR = 1
        with django_capture_on_commit_callbacks(execute=False) as callbacks:
            services.request_otp("+237690000301", "login", ip_hash="ip-1")
        # Not committed yet: the challenge is invisible to other requests, so the locks must still hold.
        assert cache.get("otp-send-lock:ip:ip-1") == 1
        assert cache.get("otp-send-lock:+237690000301") == 1
        for callback in callbacks:
            callback()
        assert cache.get("otp-send-lock:ip:ip-1") is None
        assert cache.get("otp-send-lock:+237690000301") is None

        with django_capture_on_commit_callbacks(execute=True), pytest.raises(services.TooManyRequests):
            services.request_otp("+237690000302", "login", ip_hash="ip-1")
        assert cache.get("otp-send-lock:ip:ip-1") is None
        assert cache.get("otp-send-lock:+237690000302") is None

    def test_empty_ip_hash_skips_ip_lock(self):
        with mock.patch.object(cache, "add", wraps=cache.add) as spy_add:
            services.request_otp("+237690000303", "login", ip_hash="")
        keys_locked = [call.args[0] for call in spy_add.call_args_list]
        assert "otp-send-lock:+237690000303" in keys_locked
        assert not any(k.startswith("otp-send-lock:ip:") for k in keys_locked)


class TestDeliverQueuedOtpExpiredCode:
    def test_expired_cache_key_writes_delivery_failed_key(self, sms_outbox):
        challenge = OTPChallenge.objects.create(
            phone=PHONE,
            purpose=OTPChallenge.Purpose.LOGIN,
            code_hmac="hmac-placeholder",
            expires_at="2099-01-01T00:00:00Z",
            channel="console",
        )

        services.deliver_queued_otp("console", PHONE, "missing-or-expired-ref", challenge.pk, final=True)

        assert sms_outbox == []
        cached_msg = cache.get(services.DELIVERY_FAILED_KEY.format(pk=challenge.pk))
        assert cached_msg
        assert services.delivery_failure(PHONE, OTPChallenge.Purpose.LOGIN) == cached_msg


class TestAnonymizeUser:
    def test_anonymize_user_terminates_all_sessions(self):
        user = UserFactory(phone="+237690000310", email="a@example.com", full_name="Jean")
        other = UserFactory(phone="+237690000311")

        c1, c2, c_other = Client(), Client(), Client()
        c1.force_login(user)
        c2.force_login(user)
        c_other.force_login(other)

        s1 = c1.session.session_key
        s2 = c2.session.session_key
        s_other = c_other.session.session_key
        assert Session.objects.filter(session_key__in=[s1, s2, s_other]).count() == 3

        services.anonymize_user(user)

        user.refresh_from_db()
        assert user.is_active is False
        assert user.phone == f"+0{user.pk}"
        assert user.email == ""
        assert user.full_name == ""
        assert user.has_usable_password() is False
        assert not Session.objects.filter(session_key__in=[s1, s2]).exists()
        assert Session.objects.filter(session_key=s_other).exists()
        assert c1.get(reverse("dashboard:home")).status_code == 302


class TestSetUsersActive:
    """platform.set_users_active is what the admin actions call (the duplicate in accounts was removed)."""

    def test_activates_and_deactivates_users_and_terminates_sessions(self):
        from apps.platform import services as platform

        actor = User.objects.create_superuser("+237690000399", "Super-secret-password-2026!")
        u1 = UserFactory(phone="+237690000320")
        u2 = UserFactory(phone="+237690000321")
        c1, c2 = Client(), Client()
        c1.force_login(u1)
        c2.force_login(u2)
        s1, s2 = c1.session.session_key, c2.session.session_key

        assert platform.set_users_active([u1, u2], False, actor=actor) == 2
        u1.refresh_from_db()
        u2.refresh_from_db()
        assert not u1.is_active and not u2.is_active
        assert not Session.objects.filter(session_key__in=[s1, s2]).exists()
        assert AuditLog.objects.filter(action="user.deactivate").count() == 2

        assert platform.set_users_active([u1, u2], False, actor=actor) == 0  # idempotent

        assert platform.set_users_active([u1], True, actor=actor) == 1
        u1.refresh_from_db()
        assert u1.is_active is True
        assert AuditLog.objects.filter(action="user.activate").count() == 1
