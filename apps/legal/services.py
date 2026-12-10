"""Acceptance of the current CGU + privacy policy by pro accounts."""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from .conf import LEGAL_VERSION


def needs_acceptance(user) -> bool:
    """True for a logged-in pro account that has not accepted the current version yet."""
    if not getattr(user, "is_authenticated", False) or user.is_staff or user.is_superuser:
        return False
    return user.terms_version != LEGAL_VERSION


def record_acceptance(user) -> None:
    from apps.accounts.models import User

    now = timezone.now()
    User.objects.filter(pk=user.pk).update(terms_version=LEGAL_VERSION, terms_accepted_at=now)
    user.terms_version, user.terms_accepted_at = LEGAL_VERSION, now


@transaction.atomic
def refuse_terms_and_delete_account(user) -> int:
    """Erase every live profile and anonymize the account when a pro refuses the CGU."""
    from apps.accounts.services import anonymize_user
    from apps.moderation.services import close_open_reports_for_profile
    from apps.platform.services import audit
    from apps.profiles.models import Profile
    from apps.profiles.services import delete_profile

    audit(user, "terms.refuse_delete", target=f"user:{user.pk}")
    live_profiles = list(Profile.objects.filter(user=user).exclude(status=Profile.Status.DELETED))
    for profile in live_profiles:
        delete_profile(profile)
        close_open_reports_for_profile(profile.pk)
    if not live_profiles:
        anonymize_user(user)
    return len(live_profiles)


# Privacy policy §7: handled reports and the staff audit log are kept 3 years; card attempts 90 days.
AUDIT_LOG_RETENTION_DAYS = 3 * 365
HANDLED_REPORT_RETENTION_DAYS = 3 * 365


def purge_expired_records(now=None) -> dict:
    from datetime import timedelta

    from apps.cards.services import CARD_ACTIVATION_RETENTION_DAYS, purge_old_activation_attempts
    from apps.moderation.services import purge_old_reports
    from apps.platform.services import purge_old_audit_logs

    now = now or timezone.now()
    audit_deleted = purge_old_audit_logs(now - timedelta(days=AUDIT_LOG_RETENTION_DAYS))
    reports_deleted = purge_old_reports(now - timedelta(days=HANDLED_REPORT_RETENTION_DAYS))
    attempts_deleted = purge_old_activation_attempts(days=CARD_ACTIVATION_RETENTION_DAYS, now=now)
    result = {"audit_log": audit_deleted, "reports": reports_deleted}
    if attempts_deleted:
        result["card_activation_attempts"] = attempts_deleted
    return result
