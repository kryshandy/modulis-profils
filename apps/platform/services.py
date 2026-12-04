"""Read access to platform switches. Every app checks features through this module only.

from apps.platform.services import feature, get_settings
if not feature("card_activation"): ...
"""

from __future__ import annotations

import time
from importlib import import_module

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from django.utils.translation import gettext as _

from .models import AuditLog, BlockedPhone, SiteSettings

CACHE_KEY = "platform:settings:v1"
CACHE_TTL = 30  # seconds: a toggle in the admin applies everywhere within 30 s (immediately on this process)

FEATURES = {
    "signups": "signups_enabled",
    "login": "login_enabled",
    "card_activation": "card_activation_enabled",
    "page_creation": "page_creation_enabled",
    "themes": "themes_enabled",
    "directory": "directory_enabled",
    "reports": "reports_enabled",
    "indexing": "indexing_notifications_enabled",
    "instant_publish": "instant_publish_enabled",
    "maintenance": "maintenance_mode",
    "otp_whatsapp": "otp_whatsapp_enabled",
    "otp_firebase_sms": "otp_firebase_sms_enabled",
    "otp_sms_gateway": "otp_sms_gateway_enabled",
}


def get_settings() -> SiteSettings:
    cached = cache.get(CACHE_KEY)
    if cached is not None:
        return cached
    obj, _ = SiteSettings.objects.get_or_create(pk=1)
    cache.set(CACHE_KEY, obj, CACHE_TTL)
    return obj


def invalidate() -> None:
    cache.delete(CACHE_KEY)


def feature(name: str) -> bool:
    """True if the named feature is enabled. Unknown names raise KeyError (typos must fail loudly)."""
    return bool(getattr(get_settings(), FEATURES[name]))


def enabled_otp_channels() -> list[str]:
    """Channels switched on in the admin, default channel first (configuration checked by accounts)."""
    s = get_settings()
    channels = [
        code
        for code, on in (
            (SiteSettings.OtpChannel.WHATSAPP, s.otp_whatsapp_enabled),
            (SiteSettings.OtpChannel.FIREBASE_SMS, s.otp_firebase_sms_enabled),
            (SiteSettings.OtpChannel.SMS_GATEWAY, s.otp_sms_gateway_enabled),
        )
        if on
    ]
    channels.sort(key=lambda c: c != s.otp_default_channel)
    return [str(c) for c in channels]


def is_phone_blocked(phone: str) -> bool:
    return BlockedPhone.objects.filter(phone=phone).exists()


def audit(actor, action: str, target: str = "", **details) -> None:
    AuditLog.objects.create(
        actor=actor if getattr(actor, "pk", None) else None, action=action, target=target[:200], details=details
    )


def purge_old_audit_logs(cutoff) -> int:
    """Delete audit log entries created strictly before `cutoff` (privacy retention policy)."""
    deleted, _ = AuditLog.objects.filter(created_at__lt=cutoff).delete()
    return deleted


# --- Account management (admin actions) ------------------------------------------------------


def _user_ids(users) -> set[str]:
    """Accept a user, a user id, or an iterable of either."""
    if users is None:
        return set()
    if hasattr(users, "pk") or isinstance(users, int | str):
        users = [users]
    return {str(getattr(u, "pk", u)) for u in users if getattr(u, "pk", u) is not None}


def terminate_sessions_by_user(users) -> dict[str, int]:
    """Delete every server-side session of `users` in ONE pass over the active sessions.

    Works with the database-backed session engines (db, cached_db). Returns {user id: sessions deleted}.
    """
    from django.contrib.sessions.models import Session

    wanted = _user_ids(users)
    if not wanted:
        return {}
    doomed: dict[str, list[str]] = {}
    for session in Session.objects.filter(expire_date__gt=timezone.now()).iterator():
        uid = str(session.get_decoded().get("_auth_user_id", ""))
        if uid in wanted:
            doomed.setdefault(uid, []).append(session.session_key)
    if not doomed:
        return {}
    keys = [key for user_keys in doomed.values() for key in user_keys]
    if settings.SESSION_ENGINE != "django.contrib.sessions.backends.db":
        store = import_module(settings.SESSION_ENGINE).SessionStore
        for key in keys:
            store(session_key=key).delete()  # clears the cache copy (cached_db)
    Session.objects.filter(session_key__in=keys).delete()
    return {uid: len(user_keys) for uid, user_keys in doomed.items()}


def terminate_sessions(users) -> int:
    """Delete every server-side session of `users` (a user, an id, or an iterable): "déconnecter partout"."""
    return sum(terminate_sessions_by_user(users).values())


def set_users_active(users, active: bool, *, actor=None) -> int:
    """Activate or deactivate several accounts; deactivation logs them out everywhere (one session pass).

    Returns the number of accounts whose flag changed.
    """
    users = list(users)
    if not users:
        return 0
    changed = [user for user in users if user.is_active != active]
    if changed:
        get_user_model().objects.filter(pk__in=[u.pk for u in changed]).update(is_active=active)
        for user in changed:
            user.is_active = active
    sessions = {} if active else terminate_sessions_by_user(users)
    changed_ids = {u.pk for u in changed}
    for user in users:
        count = sessions.get(str(user.pk), 0)
        if user.pk in changed_ids or count:
            audit(actor, "user.activate" if active else "user.deactivate", user.phone, sessions=count)
    return len(changed)


def set_user_active(user, active: bool, *, actor=None) -> bool:
    """Activate or deactivate an account. Deactivation also logs it out everywhere.

    Returns True when the flag changed.
    """
    return bool(set_users_active([user], active, actor=actor))


def logout_everywhere(user, *, actor=None) -> int:
    return logout_users_everywhere([user], actor=actor)


def logout_users_everywhere(users, *, actor=None) -> int:
    users = list(users)
    sessions = terminate_sessions_by_user(users)
    for user in users:
        audit(actor, "user.logout_everywhere", user.phone, sessions=sessions.get(str(user.pk), 0))
    return sum(sessions.values())


def ensure_can_block(phone: str, actor) -> None:
    """Raise PermissionDenied when `actor` may not block `phone`.

    Never one's own number; a staff or superuser account only by a superuser. `actor=None` is the
    system (management commands, tasks) and is always allowed.
    """
    if actor is None or not getattr(actor, "pk", None):
        return
    for user in get_user_model().objects.filter(phone=phone).only("pk", "is_staff", "is_superuser"):
        if user.pk == actor.pk:
            raise PermissionDenied(_("Tu ne peux pas bloquer ton propre numéro."))
        if (user.is_staff or user.is_superuser) and not actor.is_superuser:
            raise PermissionDenied(
                _("Seul un super-administrateur peut bloquer le numéro d'un membre de l'équipe Modulis.")
            )


def block_phone(phone: str, *, reason: str, actor=None) -> BlockedPhone:
    """Refuse this number at login/sign-up, deactivate its account and log it out everywhere.

    Raises PermissionDenied (see ensure_can_block) before changing anything.
    """
    ensure_can_block(phone, actor)
    blocked, created = BlockedPhone.objects.get_or_create(
        phone=phone, defaults={"reason": reason[:200], "created_by": actor if getattr(actor, "pk", None) else None}
    )
    if created:
        audit(actor, "phone.block", phone, reason=reason[:200])
    set_users_active(get_user_model().objects.filter(phone=phone), False, actor=actor)
    return blocked


def unblock_phone(phone: str, *, actor=None, reactivate: bool = True) -> bool:
    """Lift the block. With `reactivate`, the matching account can log in again."""

    deleted, _ = BlockedPhone.objects.filter(phone=phone).delete()
    if deleted:
        audit(actor, "phone.unblock", phone)
    if reactivate:
        set_users_active(get_user_model().objects.filter(phone=phone), True, actor=actor)
    return bool(deleted)


# --- Control center --------------------------------------------------------------------------


def update_settings(actor, section: str, values: dict) -> dict:
    """Apply `values` (field -> new value) to the singleton, audit the diff and invalidate the cache.

    Returns {field: [old, new]} for the fields that actually changed (empty dict: nothing saved).
    """
    obj, _ = SiteSettings.objects.get_or_create(pk=1)
    changes = {}
    for field, new in values.items():
        old = getattr(obj, field)
        if old != new:
            changes[field] = [old, new]
            setattr(obj, field, new)
    if changes:
        obj.updated_by = actor if getattr(actor, "pk", None) else None
        obj.save()  # SiteSettings.save() invalidates the cache
        audit(actor, "settings.update", section, changes={k: [str(o), str(n)] for k, (o, n) in changes.items()})
    return changes


HEARTBEAT_KEY = "platform:huey:heartbeat"
HEARTBEAT_LATE_SECONDS = 3 * 60


def record_heartbeat() -> float:

    now = time.time()
    cache.set(HEARTBEAT_KEY, now, 24 * 60 * 60)
    return now


def heartbeat_age() -> float | None:
    """Seconds since the Huey worker last ran its heartbeat task (None: never seen)."""

    value = cache.get(HEARTBEAT_KEY)
    return None if value is None else max(0.0, time.time() - float(value))
