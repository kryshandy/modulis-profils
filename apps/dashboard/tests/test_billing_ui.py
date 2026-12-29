import pytest
from django.urls import reverse
from django.utils import timezone

from apps.accounts.tests.otp_helpers import mark_recently_verified
from apps.billing.models import Plan, Subscription
from apps.billing.services import current_plan_code, grant_plan
from tests.factories import ProfileFactory

pytestmark = pytest.mark.django_db


class TestBillingUI:
    def test_requires_login(self, client):
        response = client.get(reverse("dashboard:billing"))
        assert response.status_code == 302
        assert reverse("dashboard:login") in response["Location"]

    def test_displays_current_plan_and_public_plans_with_xaf_prices(self, logged_client, profile):
        response = logged_client.get(reverse("dashboard:billing"))
        assert response.status_code == 200
        body = response.content.decode()
        assert "Offre &amp; Abonnement" in body or "Offre & Abonnement" in body
        assert "Gratuit" in body
        assert "Essentiel" in body
        assert "Pro" in body
        assert "Équipe" in body
        assert "XAF" in body
        assert "12" in body and "30" in body

    def test_post_switches_plan_and_grants_subscription(self, logged_client, profile):
        assert current_plan_code(profile) == Plan.Code.FREE
        response = logged_client.post(
            reverse("dashboard:billing"),
            {"plan_code": Plan.Code.ESSENTIEL},
            follow=True,
        )
        assert response.status_code == 200
        assert current_plan_code(profile) == Plan.Code.ESSENTIEL
        body = response.content.decode()
        assert "Essentiel" in body
        assert "activée" in body

    def test_post_same_plan_does_not_duplicate_subscription(self, logged_client, profile):
        pro = Plan.objects.get(code=Plan.Code.PRO)
        grant_plan(profile, pro)
        initial_count = Subscription.objects.filter(profile=profile).count()

        response = logged_client.post(
            reverse("dashboard:billing"),
            {"plan_code": Plan.Code.PRO},
            follow=True,
        )
        assert response.status_code == 200
        assert Subscription.objects.filter(profile=profile).count() == initial_count
        assert "déjà" in response.content.decode()

    def test_post_invalid_plan_shows_error(self, logged_client, profile):
        response = logged_client.post(
            reverse("dashboard:billing"),
            {"plan_code": "inexistant"},
            follow=True,
        )
        assert response.status_code == 200
        assert current_plan_code(profile) == Plan.Code.FREE

    def test_idor_cannot_change_other_users_profile_plan(self, logged_client, profile):
        other_profile = ProfileFactory()
        response = logged_client.post(
            reverse("dashboard:billing"),
            {"plan_code": Plan.Code.PRO, "profile_id": other_profile.pk},
        )
        assert response.status_code == 302
        assert current_plan_code(other_profile) == Plan.Code.FREE
        assert current_plan_code(profile) == Plan.Code.PRO

    def test_suspended_profile_cannot_post_plan_change(self, logged_client, profile):
        profile.status = profile.Status.SUSPENDED
        profile.save(update_fields=["status"])
        response = logged_client.post(
            reverse("dashboard:billing"),
            {"plan_code": Plan.Code.ESSENTIEL},
        )
        assert response.status_code == 403
        assert current_plan_code(profile) == Plan.Code.FREE


class TestBillingWithoutDemoMode:
    """Production behaviour: no online payment yet, so a paid plan is never granted for free."""

    @pytest.fixture(autouse=True)
    def _production(self, settings):
        settings.BILLING_DEMO_MODE = False

    def test_paid_plan_is_not_granted(self, logged_client, profile):
        response = logged_client.post(reverse("dashboard:billing"), {"plan_code": Plan.Code.PRO}, follow=True)
        assert response.status_code == 200
        assert current_plan_code(profile) == Plan.Code.FREE
        assert not Subscription.objects.filter(profile=profile).exists()
        body = response.content.decode()
        assert "Le paiement en ligne arrive bientôt" in body
        assert "Mode démo interne" not in body

    def test_back_to_free_plan_stays_possible(self, logged_client, profile):
        grant_plan(profile, Plan.objects.get(code=Plan.Code.PRO))
        mark_recently_verified(logged_client, profile.user)
        logged_client.post(reverse("dashboard:billing"), {"plan_code": Plan.Code.FREE})
        assert current_plan_code(profile) == Plan.Code.FREE


def test_back_to_free_cancels_instead_of_granting_a_free_subscription(logged_client, profile):
    """A "free" subscription would hide a paid one granted later with an earlier end date."""
    pro = Plan.objects.get(code=Plan.Code.PRO)
    paid = grant_plan(profile, pro)
    mark_recently_verified(logged_client, profile.user)
    logged_client.post(reverse("dashboard:billing"), {"plan_code": Plan.Code.FREE})
    paid.refresh_from_db()
    assert paid.status == Subscription.Status.CANCELLED
    assert not Subscription.objects.filter(profile=profile, plan__code=Plan.Code.FREE).exists()
    grant_plan(profile, Plan.objects.get(code=Plan.Code.ESSENTIEL), days=30)
    assert current_plan_code(profile) == Plan.Code.ESSENTIEL


def test_screen_shows_the_end_of_renewals_paid_in_advance(logged_client, profile):
    pro = Plan.objects.get(code=Plan.Code.PRO)
    first, second = grant_plan(profile, pro), grant_plan(profile, pro)
    body = logged_client.get(reverse("dashboard:billing")).content.decode()
    assert f"jusqu'au {timezone.localtime(second.ends_at):%d/%m/%Y}" in body.replace("&#x27;", "'")
    assert f"{timezone.localtime(first.ends_at):%d/%m/%Y}" not in body


def test_leaving_a_paid_plan_requires_a_recent_code(logged_client, profile):
    """Cancelling is immediate and final: a stolen session alone must not make a pro lose a paid plan."""
    paid = grant_plan(profile, Plan.objects.get(code=Plan.Code.PRO))
    response = logged_client.post(reverse("dashboard:billing"), {"plan_code": Plan.Code.FREE})
    assert response["Location"] == reverse("dashboard:reauth")
    assert logged_client.session["reauth_next"] == reverse("dashboard:billing")
    paid.refresh_from_db()
    assert paid.status == Subscription.Status.ACTIVE
    assert current_plan_code(profile) == Plan.Code.PRO


def test_free_plan_form_asks_confirmation_when_leaving_a_paid_plan(logged_client, profile):
    grant_plan(profile, Plan.objects.get(code=Plan.Code.PRO))
    body = logged_client.get(reverse("dashboard:billing")).content.decode()
    assert "data-confirm=" in body


def test_without_demo_mode_paid_plans_offer_a_contact_link(logged_client, profile, settings):
    settings.BILLING_DEMO_MODE = False
    body = logged_client.get(reverse("dashboard:billing")).content.decode()
    assert f"mailto:{settings.LEGAL_EMAIL}" in body
    assert 'value="pro"' not in body  # no form that would pretend to activate a paid plan
