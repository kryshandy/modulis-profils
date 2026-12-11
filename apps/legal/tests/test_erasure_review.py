"""End-of-batch security review (hardening merge): erasure must cover every trace of the account."""

from unittest import mock

import pytest
from django.contrib.sessions.models import Session
from django.core.exceptions import ValidationError
from django.test import Client
from django.urls import reverse

from apps.accounts.tests.otp_helpers import mark_recently_verified
from apps.billing.models import Plan
from apps.billing.services import grant_plan
from apps.legal.export import export_user_data
from apps.moderation.models import Report
from apps.profiles.models import Profile
from apps.themes import manifest
from apps.themes.models import UserTemplate
from tests.factories import ProfileFactory, UserFactory

pytestmark = pytest.mark.django_db

MANIFEST = {"schema": "modulis-theme/v1", "meta": {"name": "Paul Plombier"}}


def _refuse(client, user, django_capture_on_commit_callbacks):
    client.force_login(user)
    mark_recently_verified(client, user)
    with django_capture_on_commit_callbacks(execute=True):
        return client.post(reverse("legal:refuse_delete"), {"confirm_delete": "1"})


def test_refusing_the_cgu_erases_the_accounts_shared_templates(client, django_capture_on_commit_callbacks):
    user = UserFactory(terms_version="2000-01-01")
    ProfileFactory(user=user)
    UserTemplate.objects.create(
        owner=user, name="Paul Plombier", share_code="MOD-PAUL-0001", is_shared=True, manifest=MANIFEST
    )
    other_tpl = UserTemplate.objects.create(owner=UserFactory(), name="Autre", share_code="MOD-AUTR-0001")

    assert _refuse(client, user, django_capture_on_commit_callbacks).status_code == 302

    assert not UserTemplate.objects.filter(owner=user).exists()
    assert UserTemplate.objects.filter(pk=other_tpl.pk).exists()


def test_deleting_the_last_page_from_the_dashboard_also_erases_templates():
    from apps.profiles.services import delete_profile

    profile = ProfileFactory()
    UserTemplate.objects.create(owner=profile.user, name="X", share_code="MOD-XXXX-0001", manifest=MANIFEST)

    delete_profile(profile)

    assert not UserTemplate.objects.filter(owner=profile.user).exists()


def test_share_code_of_an_inactive_owner_cannot_be_imported():
    owner = UserFactory(is_active=False)
    UserTemplate.objects.create(
        owner=owner, name="Ancien", share_code="MOD-OLDD-0001", is_shared=True, manifest=MANIFEST
    )

    with pytest.raises(ValidationError):
        manifest.import_by_share_code(ProfileFactory(), "MOD-OLDD-0001")


def test_suspended_profile_keeps_its_open_reports_after_cgu_refusal(client, django_capture_on_commit_callbacks):
    user = UserFactory(terms_version="2000-01-01")
    suspended = ProfileFactory(user=user, status=Profile.Status.SUSPENDED)
    active = ProfileFactory(user=user)
    report_suspended = Report.objects.create(profile=suspended, reason=Report.Reason.SPAM)
    report_active = Report.objects.create(profile=active, reason=Report.Reason.SPAM)

    _refuse(client, user, django_capture_on_commit_callbacks)

    report_suspended.refresh_from_db()
    report_active.refresh_from_db()
    assert report_suspended.status == Report.Status.OPEN  # moderators still see it
    assert report_active.status == Report.Status.DISMISSED


def test_export_omits_the_staff_internal_subscription_note():
    profile = ProfileFactory()
    grant_plan(profile, Plan.objects.get(code="essentiel"), note="Client difficile, payé en retard")

    data = export_user_data(profile.user)

    subscription = data["pages"][0]["abonnements"][0]
    assert "note" not in subscription
    assert "Client difficile" not in str(data)


def test_deleting_a_page_from_settings_closes_its_open_reports():
    from apps.profiles.services import delete_profile

    profile = ProfileFactory()
    report = Report.objects.create(profile=profile, reason=Report.Reason.SPAM)

    delete_profile(profile)

    report.refresh_from_db()
    assert report.status == Report.Status.DISMISSED


def test_admin_batch_erasure_ends_every_session_in_one_pass(admin_client, django_capture_on_commit_callbacks):
    owners = [UserFactory() for _ in range(3)]
    pages = [ProfileFactory(user=owner) for owner in owners]
    for owner in owners:  # each pro is logged in somewhere
        Client().force_login(owner)
    assert Session.objects.count() >= 3

    from apps.platform import services as platform

    url = reverse("admin:profiles_profile_changelist")
    data = {"action": "erase_permanently", "_selected_action": [p.pk for p in pages], "confirm_erase": "yes"}
    with (
        mock.patch.object(platform, "terminate_sessions_by_user", wraps=platform.terminate_sessions_by_user) as scan,
        django_capture_on_commit_callbacks(execute=True),
    ):
        assert admin_client.post(url, data).status_code == 302

    assert scan.call_count == 1  # not one full scan of the session table per account
    remaining = {str(s.get_decoded().get("_auth_user_id")) for s in Session.objects.all()}
    assert not remaining & {str(o.pk) for o in owners}
    for owner in owners:
        owner.refresh_from_db()
        assert owner.is_active is False


def test_cgu_refusal_erases_urls_for_search_engines(client, django_capture_on_commit_callbacks):
    """Current and former addresses answer 410 noindex, leave the sitemap and are pushed to IndexNow."""
    from apps.profiles.services import change_slug
    from apps.seo.models import IndexingQueue
    from apps.seo.tests.utils import indexable_profile

    profile = indexable_profile()
    old_slug = profile.slug
    change_slug(profile, f"{old_slug}-pro")
    profile.refresh_from_db()
    profile.user.terms_version = "2000-01-01"
    profile.user.save(update_fields=["terms_version"])
    IndexingQueue.objects.all().delete()

    _refuse(client, profile.user, django_capture_on_commit_callbacks)

    for slug in (profile.slug, old_slug):
        response = client.get(f"/{slug}")
        assert response.status_code == 410, slug
        assert "noindex" in response["X-Robots-Tag"]
    queued = set(IndexingQueue.objects.values_list("url", flat=True))
    assert {f"https://profils.test/{profile.slug}", f"https://profils.test/{old_slug}"} <= queued
    assert any("/villes/" in url for url in queued)
    sitemap = client.get("/sitemap.xml").content
    assert profile.slug.encode() not in sitemap and old_slug.encode() not in sitemap
