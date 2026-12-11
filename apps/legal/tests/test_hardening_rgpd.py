from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.accounts.tests.otp_helpers import mark_recently_verified
from apps.cards.models import Card, CardActivationAttempt
from apps.cards.services import activate_card
from apps.legal.conf import LEGAL_VERSION
from apps.legal.export import export_user_data
from apps.legal.tasks import purge_expired_records_task
from apps.moderation.models import Report
from apps.moderation.services import close_open_reports_for_profile, purge_old_reports
from apps.platform.models import AuditLog
from apps.platform.services import purge_old_audit_logs
from apps.profiles.models import Profile
from apps.themes.models import ProfileTheme, Theme, UserTemplate
from tests.factories import CardFactory, ProfileFactory, UserFactory

pytestmark = pytest.mark.django_db


# --- RGPD export --------------------------------------------------------------------------------


def test_export_includes_profile_theme_data():
    profile = ProfileFactory()
    theme = Theme.objects.create(
        code="export-test-theme",
        name="Export Test",
        category=Theme.Category.UNIVERSEL,
    )
    published_at = timezone.now().replace(microsecond=0)
    ProfileTheme.objects.create(
        profile=profile,
        theme=theme,
        palette={"primary": "#0A7F7D", "accent": "#00D6B4"},
        font_pair="editorial",
        corners=ProfileTheme.Corners.SOFT,
        hero_variant=Theme.Layout.EDITORIAL,
        cta_label="Demander un devis",
        sections=[{"key": "services", "visible": True}],
        published_at=published_at,
        published_version=3,
    )

    data = export_user_data(profile.user)
    exported_theme = data["pages"][0]["theme"]
    assert exported_theme == {
        "theme": "export-test-theme",
        "palette": {"primary": "#0A7F7D", "accent": "#00D6B4"},
        "font_pair": "editorial",
        "corners": ProfileTheme.Corners.SOFT,
        "hero_variant": Theme.Layout.EDITORIAL,
        "cta_label": "Demander un devis",
        "sections": [{"key": "services", "visible": True}],
        "style_options": {},
        "published_at": published_at.isoformat(),
        "published_version": 3,
    }


def test_export_without_profile_theme_sets_none():
    profile = ProfileFactory()
    data = export_user_data(profile.user)
    assert data["pages"][0]["theme"] is None
    assert data["modeles_personnalises"] == []


def test_export_includes_own_custom_templates_only():
    user = UserFactory()
    manifest = {"schema": "modulis-theme/v1", "meta": {"name": "Mon modèle"}}
    UserTemplate.objects.create(
        owner=user, name="Mon modèle", share_code="MOD-AAAA-BBBB", is_shared=True, manifest=manifest
    )
    UserTemplate.objects.create(owner=UserFactory(), name="Pas à moi", share_code="MOD-CCCC-DDDD")

    data = export_user_data(user)

    assert len(data["modeles_personnalises"]) == 1
    exported = data["modeles_personnalises"][0]
    assert exported["name"] == "Mon modèle"
    assert exported["share_code"] == "MOD-AAAA-BBBB"
    assert exported["is_shared"] is True
    assert exported["manifest"] == manifest
    assert "owner" not in exported


# --- Autonomous CGU refusal / account deletion --------------------------------------------------


def test_accept_screen_offers_autonomous_deletion(client):
    user = UserFactory(terms_version="2000-01-01")
    ProfileFactory(user=user)
    client.force_login(user)

    response = client.get(reverse("legal:accept"))
    assert response.status_code == 200
    body = response.content.decode()
    assert reverse("legal:refuse_delete") in body
    assert "écris-nous" not in body


def test_refuse_delete_requires_login(client):
    response = client.post(reverse("legal:refuse_delete"), {"confirm_delete": "1"})
    assert response.status_code == 302
    assert reverse("dashboard:login") in response["Location"]


def test_refuse_delete_requires_confirmation_checkbox(client):
    user = UserFactory(terms_version="2000-01-01")
    profile = ProfileFactory(user=user)
    client.force_login(user)

    response = client.post(reverse("legal:refuse_delete"), {"next": "/espace/"})
    assert response.status_code == 400
    assert 'id="delete-error"' in response.content.decode()
    user.refresh_from_db()
    profile.refresh_from_db()
    assert user.is_active is True
    assert profile.status == Profile.Status.ACTIVE


def test_refuse_delete_erases_all_profiles_closes_reports_and_anonymizes(client, django_capture_on_commit_callbacks):
    user = UserFactory(phone="+237690112233", email="pro@exemple.cm", full_name="Paul", terms_version="2000-01-01")
    p1 = ProfileFactory(user=user, slug="paul-plombier")
    p2 = ProfileFactory(user=user, slug="paul-electricien")
    card = CardFactory()
    activate_card(card, p1)
    open_report = Report.objects.create(profile=p1, reason=Report.Reason.SPAM)

    client.force_login(user)
    mark_recently_verified(client, user)
    with django_capture_on_commit_callbacks(execute=True):
        response = client.post(reverse("legal:refuse_delete"), {"confirm_delete": "1", "next": "/espace/parametres"})

    assert response.status_code == 302
    assert response["Location"] == reverse("dashboard:login")
    assert "_auth_user_id" not in client.session

    p1.refresh_from_db()
    p2.refresh_from_db()
    card.refresh_from_db()
    open_report.refresh_from_db()
    user.refresh_from_db()

    assert p1.status == Profile.Status.DELETED
    assert p2.status == Profile.Status.DELETED
    assert card.status == Card.Status.DISABLED
    assert card.disabled_reason == Card.DisabledReason.PROFILE_DELETED
    assert open_report.status == Report.Status.DISMISSED
    assert open_report.handled_at is not None

    assert user.phone == f"+0{user.pk}"
    assert user.email == ""
    assert user.full_name == ""
    assert user.is_active is False
    assert user.phone_verified_at is None
    assert not user.has_usable_password()

    log = AuditLog.objects.get(action="terms.refuse_delete")
    assert log.target == f"user:{user.pk}"
    assert "+237690112233" not in log.target


def test_refuse_delete_account_with_zero_profiles_anonymizes_user(client):
    user = UserFactory(phone="+237690445566", terms_version="")
    client.force_login(user)
    mark_recently_verified(client, user)

    response = client.post(reverse("legal:refuse_delete"), {"confirm_delete": "1"})
    assert response.status_code == 302
    assert response["Location"] == reverse("dashboard:login")
    assert "_auth_user_id" not in client.session

    user.refresh_from_db()
    assert user.phone == f"+0{user.pk}"
    assert user.is_active is False


def test_refuse_delete_ignores_staff_and_accepted_users(client):
    staff = UserFactory(terms_version="", is_staff=True)
    client.force_login(staff)
    resp_staff = client.post(reverse("legal:refuse_delete"), {"confirm_delete": "1"})
    assert resp_staff.status_code == 302
    staff.refresh_from_db()
    assert staff.is_active is True

    accepted = UserFactory(terms_version=LEGAL_VERSION)
    profile = ProfileFactory(user=accepted)
    client.force_login(accepted)
    resp_accepted = client.post(reverse("legal:refuse_delete"), {"confirm_delete": "1"})
    assert resp_accepted.status_code == 302
    accepted.refresh_from_db()
    profile.refresh_from_db()
    assert accepted.is_active is True
    assert profile.status == Profile.Status.ACTIVE


# --- Cross-app retention & purge ----------------------------------------------------------------


def test_purge_old_audit_logs_helper():
    now = timezone.now()
    cutoff = now - timedelta(days=365)
    old_log = AuditLog.objects.create(action="old.action")
    recent_log = AuditLog.objects.create(action="new.action")
    AuditLog.objects.filter(pk=old_log.pk).update(created_at=cutoff - timedelta(days=1))
    AuditLog.objects.filter(pk=recent_log.pk).update(created_at=cutoff + timedelta(days=1))

    assert purge_old_audit_logs(cutoff) == 1
    assert not AuditLog.objects.filter(pk=old_log.pk).exists()
    assert AuditLog.objects.filter(pk=recent_log.pk).exists()


def test_purge_old_reports_and_close_open_reports():
    now = timezone.now()
    cutoff = now - timedelta(days=3 * 365)
    old_time = cutoff - timedelta(days=5)

    active = ProfileFactory()
    deleted_profile = ProfileFactory(status=Profile.Status.DELETED)
    other = ProfileFactory()

    r_handled_old = Report.objects.create(profile=active, reason="spam", status=Report.Status.ACTIONED)
    r_open_active_old = Report.objects.create(profile=active, reason="scam", status=Report.Status.OPEN)
    r_open_deleted_old = Report.objects.create(profile=deleted_profile, reason="spam", status=Report.Status.OPEN)
    r_open_deleted_recent = Report.objects.create(profile=deleted_profile, reason="spam", status=Report.Status.OPEN)
    Report.objects.filter(pk__in=[r_handled_old.pk, r_open_active_old.pk, r_open_deleted_old.pk]).update(
        created_at=old_time
    )

    assert purge_old_reports(cutoff) == 2
    assert not Report.objects.filter(pk__in=[r_handled_old.pk, r_open_deleted_old.pk]).exists()
    assert Report.objects.filter(pk=r_open_active_old.pk).exists()
    assert Report.objects.filter(pk=r_open_deleted_recent.pk).exists()

    r_other = Report.objects.create(profile=other, reason="other", status=Report.Status.OPEN)
    assert close_open_reports_for_profile(active.pk) == 1
    r_open_active_old.refresh_from_db()
    r_other.refresh_from_db()
    assert r_open_active_old.status == Report.Status.DISMISSED
    assert r_open_active_old.handled_at is not None
    assert r_other.status == Report.Status.OPEN


def test_purge_expired_records_task_runs_all_purges():
    now = timezone.now()
    old_3y = now - timedelta(days=3 * 365 + 2)
    old_91d = now - timedelta(days=91)
    keep_89d = now - timedelta(days=89)

    active = ProfileFactory()
    deleted_profile = ProfileFactory(status=Profile.Status.DELETED)

    old_log = AuditLog.objects.create(action="old")
    AuditLog.objects.filter(pk=old_log.pk).update(created_at=old_3y)
    recent_log = AuditLog.objects.create(action="recent")

    handled_old = Report.objects.create(profile=active, reason="spam", status=Report.Status.DISMISSED)
    open_deleted_old = Report.objects.create(profile=deleted_profile, reason="spam", status=Report.Status.OPEN)
    open_active_old = Report.objects.create(profile=active, reason="spam", status=Report.Status.OPEN)
    Report.objects.filter(pk__in=[handled_old.pk, open_deleted_old.pk, open_active_old.pk]).update(created_at=old_3y)

    card = CardFactory()
    expired_attempt = CardActivationAttempt.objects.create(card=card, ip_hash="old", success=False)
    recent_attempt = CardActivationAttempt.objects.create(card=card, ip_hash="recent", success=False)
    CardActivationAttempt.objects.filter(pk=expired_attempt.pk).update(created_at=old_91d)
    CardActivationAttempt.objects.filter(pk=recent_attempt.pk).update(created_at=keep_89d)

    result = purge_expired_records_task.call_local()

    assert result == {"audit_log": 1, "reports": 2, "card_activation_attempts": 1}
    assert AuditLog.objects.filter(pk=recent_log.pk).exists()
    assert not AuditLog.objects.filter(pk=old_log.pk).exists()
    assert Report.objects.filter(pk=open_active_old.pk).exists()
    assert not Report.objects.filter(pk__in=[handled_old.pk, open_deleted_old.pk]).exists()
    assert CardActivationAttempt.objects.filter(pk=recent_attempt.pk).exists()
    assert not CardActivationAttempt.objects.filter(pk=expired_attempt.pk).exists()


def test_privacy_policy_documents_card_activation_retention(client):
    body = client.get(reverse("legal:privacy")).content.decode()
    assert "Tentatives d'activation de carte" in body
    assert "90 jours" in body
