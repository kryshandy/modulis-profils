"""Irreversible erasures need a fresh proof of phone possession (apps.accounts.reauth)."""

import time

import pytest
from django.urls import reverse

from apps.accounts.models import OTPChallenge
from apps.accounts.reauth import SESSION_VERIFIED
from apps.accounts.tests.otp_helpers import configure_firebase, mark_recently_verified
from apps.cards.models import Card
from apps.profiles.models import Profile
from tests.factories import CardFactory, ProfileFactory, UserFactory

from .helpers import code_from

pytestmark = pytest.mark.django_db

SETTINGS_URL = reverse("dashboard:settings")
REAUTH_URL = reverse("dashboard:reauth")


def _delete(client, profile):
    return client.post(SETTINGS_URL, {"action": "delete", "confirm": profile.slug})


def _send_and_verify(client, sms_outbox, capture):
    with capture(execute=True):
        assert client.post(REAUTH_URL, {"action": "send"})["Location"] == REAUTH_URL
    return client.post(REAUTH_URL, {"action": "verify", "code": code_from(sms_outbox)})


class TestSettingsDelete:
    def test_refused_without_recent_code(self, logged_client, profile):
        card = CardFactory(status=Card.Status.ACTIVE, profile=profile)
        response = _delete(logged_client, profile)
        assert response.status_code == 302
        assert response["Location"] == REAUTH_URL
        profile.refresh_from_db()
        card.refresh_from_db()
        assert profile.status == Profile.Status.ACTIVE
        assert card.status == Card.Status.ACTIVE
        assert "_auth_user_id" in logged_client.session

    def test_wrong_slug_still_shows_form_error_first(self, logged_client, profile):
        response = logged_client.post(SETTINGS_URL, {"action": "delete", "confirm": "oui"})
        assert response.status_code == 200

    def test_accepted_after_code(self, logged_client, profile, sms_outbox, django_capture_on_commit_callbacks):
        _delete(logged_client, profile)
        page = logged_client.get(REAUTH_URL).content.decode()
        assert "Confirme que c" in page and "Recevoir mon code" in page
        response = _send_and_verify(logged_client, sms_outbox, django_capture_on_commit_callbacks)
        assert response["Location"] == SETTINGS_URL + "?suppression=1"
        # The confirmation comes back open, then the erasure goes through.
        assert "<details open>" in logged_client.get(response["Location"]).content.decode()
        response = _delete(logged_client, profile)
        assert response["Location"] == reverse("dashboard:login")
        profile.refresh_from_db()
        assert profile.status == Profile.Status.DELETED

    def test_code_goes_to_the_account_phone_only(self, logged_client, profile, django_capture_on_commit_callbacks):
        with django_capture_on_commit_callbacks(execute=True):
            logged_client.post(REAUTH_URL, {"action": "send", "phone": "+237690999999"})
        challenge = OTPChallenge.objects.get(purpose="reauth")
        assert challenge.phone == profile.user.phone

    def test_wrong_code_keeps_attempt_counter_and_refuses(
        self, logged_client, profile, sms_outbox, django_capture_on_commit_callbacks
    ):
        with django_capture_on_commit_callbacks(execute=True):
            logged_client.post(REAUTH_URL, {"action": "send"})
        good = code_from(sms_outbox)
        wrong = "000000" if good != "000000" else "111111"
        response = logged_client.post(REAUTH_URL, {"action": "verify", "code": wrong})
        assert response.status_code == 200
        assert "Code incorrect" in response.content.decode()
        # Committed despite the error (ATOMIC_REQUESTS): brute force stays capped.
        assert OTPChallenge.objects.get(purpose="reauth", consumed_at__isnull=True).attempts == 1
        assert SESSION_VERIFIED not in logged_client.session
        assert _delete(logged_client, profile)["Location"] == REAUTH_URL

    def test_expired_proof_is_refused(self, logged_client, profile, settings):
        mark_recently_verified(logged_client, profile.user, age=settings.REAUTH_MAX_AGE_SECONDS + 1)
        assert _delete(logged_client, profile)["Location"] == REAUTH_URL

    def test_proof_of_another_user_is_refused(self, logged_client, profile):
        mark_recently_verified(logged_client, UserFactory())
        assert _delete(logged_client, profile)["Location"] == REAUTH_URL

    def test_recent_proof_is_enough(self, logged_client, profile):
        mark_recently_verified(logged_client, profile.user)
        assert _delete(logged_client, profile)["Location"] == reverse("dashboard:login")


class TestCardLost:
    """Disabling a card is final: same fresh proof as an erasure, then back to the cards screen."""

    def test_full_flow_code_then_disable(self, logged_client, profile, sms_outbox, django_capture_on_commit_callbacks):
        card = CardFactory(status=Card.Status.ACTIVE, profile=profile)
        url = reverse("dashboard:card_lost", args=[card.pk])
        assert logged_client.post(url)["Location"] == REAUTH_URL
        page = logged_client.get(REAUTH_URL).content.decode()
        assert "action définitive" in page and "supprimer des données" not in page
        card.refresh_from_db()
        assert card.status == Card.Status.ACTIVE
        response = _send_and_verify(logged_client, sms_outbox, django_capture_on_commit_callbacks)
        assert response["Location"] == reverse("dashboard:cards")
        assert logged_client.post(url)["Location"] == reverse("dashboard:cards")
        card.refresh_from_db()
        assert card.status == Card.Status.DISABLED
        assert card.disabled_reason == "lost"


class TestLoginGivesProof:
    def test_login_code_counts_as_recent_proof(self, client, sms_outbox, django_capture_on_commit_callbacks):
        profile = ProfileFactory(user__phone="+237690000044")
        with django_capture_on_commit_callbacks(execute=True):
            client.post(reverse("dashboard:login"), {"phone": "690 00 00 44"})
        client.post(reverse("dashboard:verify"), {"action": "verify", "code": code_from(sms_outbox)})
        proof = client.session[SESSION_VERIFIED]
        assert proof["uid"] == profile.user_id and abs(proof["at"] - time.time()) < 5
        assert _delete(client, profile)["Location"] == reverse("dashboard:login")


class TestProofEdgeCases:
    def test_future_or_malformed_proof_is_refused(self, logged_client, profile):
        for value in ({"uid": profile.user_id, "at": int(time.time()) + 3600}, "yes", {"uid": profile.user_id}):
            session = logged_client.session
            session[SESSION_VERIFIED] = value
            session.save()
            assert _delete(logged_client, profile)["Location"] == REAUTH_URL

    def test_logout_drops_the_proof(self, logged_client, profile):
        mark_recently_verified(logged_client, profile.user)
        logged_client.post(reverse("dashboard:logout"))
        logged_client.force_login(profile.user)
        assert SESSION_VERIFIED not in logged_client.session

    def test_external_next_is_neutralised(self, logged_client, profile, sms_outbox, django_capture_on_commit_callbacks):
        session = logged_client.session
        session["reauth_next"] = "https://evil.example/x"
        session.save()
        response = _send_and_verify(logged_client, sms_outbox, django_capture_on_commit_callbacks)
        assert response["Location"] == SETTINGS_URL

    def test_support_fallback_when_sending_fails(self, logged_client, settings, monkeypatch):
        from apps.accounts.services import LoginDisabled
        from apps.dashboard.views import auth

        settings.SUPPORT_WHATSAPP = "+237690000999"

        def refuse(*args, **kwargs):
            raise LoginDisabled("indisponible")

        monkeypatch.setattr(auth, "request_otp", refuse)
        page = logged_client.post(REAUTH_URL, {"action": "send"}).content.decode()
        assert "indisponible" in page and "wa.me/237690000999" in page


class TestReauthScreen:
    def test_requires_login(self, client):
        assert reverse("dashboard:login") in client.get(REAUTH_URL)["Location"]

    def test_verify_before_send_is_rejected(self, logged_client):
        assert logged_client.post(REAUTH_URL, {"action": "verify", "code": "123456"}).status_code == 400

    def test_no_inline_script(self, logged_client):
        assert "<script>" not in logged_client.get(REAUTH_URL).content.decode()


class TestLegalRefuseDelete:
    def test_refused_without_code_then_accepted(self, client, sms_outbox, django_capture_on_commit_callbacks):
        user = UserFactory(terms_version="2000-01-01")
        profile = ProfileFactory(user=user)
        client.force_login(user)
        response = client.post(reverse("legal:refuse_delete"), {"confirm_delete": "1", "next": "/espace/"})
        assert response["Location"] == REAUTH_URL
        user.refresh_from_db()
        assert user.is_active
        # The terms middleware lets the re-verification screen through.
        assert client.get(REAUTH_URL).status_code == 200
        response = _send_and_verify(client, sms_outbox, django_capture_on_commit_callbacks)
        assert response["Location"].startswith(reverse("legal:accept") + "?")
        page = client.get(response["Location"]).content.decode()
        assert 'lg-accept__hint" open' in page and "C&#x27;est bien toi" in page
        with django_capture_on_commit_callbacks(execute=True):
            response = client.post(reverse("legal:refuse_delete"), {"confirm_delete": "1", "next": "/espace/"})
        assert response["Location"] == reverse("dashboard:login")
        user.refresh_from_db()
        profile.refresh_from_db()
        assert not user.is_active
        assert profile.status == Profile.Status.DELETED


class TestFirebaseReauth:
    @pytest.fixture
    def profile(self, db):
        return ProfileFactory(user__phone="+237690000055")  # a number Firebase claims can carry

    @pytest.fixture
    def keys(self, settings, monkeypatch):
        from apps.accounts.tests.otp_helpers import FirebaseKeys

        configure_firebase(settings)
        k = FirebaseKeys()
        k.install(monkeypatch)
        return k

    def _start(self, client, django_capture_on_commit_callbacks):
        with django_capture_on_commit_callbacks(execute=True):
            client.post(REAUTH_URL, {"action": "send", "channel": "firebase_sms"})
        page = client.get(REAUTH_URL).content.decode()
        assert f'data-verify-url="{reverse("dashboard:reauth_firebase")}"' in page

    def test_token_for_account_phone_gives_proof(
        self, logged_client, profile, keys, django_capture_on_commit_callbacks
    ):
        self._start(logged_client, django_capture_on_commit_callbacks)
        response = logged_client.post(
            reverse("dashboard:reauth_firebase"), {"id_token": keys.token(profile.user.phone)}
        )
        assert response.status_code == 200, response.json()
        assert response.json()["redirect"] == SETTINGS_URL
        assert logged_client.session[SESSION_VERIFIED]["uid"] == profile.user_id

    def test_token_for_other_phone_is_refused(self, logged_client, profile, keys, django_capture_on_commit_callbacks):
        self._start(logged_client, django_capture_on_commit_callbacks)
        response = logged_client.post(reverse("dashboard:reauth_firebase"), {"id_token": keys.token("+237690999998")})
        assert response.status_code == 400
        assert SESSION_VERIFIED not in logged_client.session

    def test_without_pending_challenge_is_refused(self, logged_client, profile, keys):
        response = logged_client.post(
            reverse("dashboard:reauth_firebase"), {"id_token": keys.token(profile.user.phone)}
        )
        assert response.status_code == 400
