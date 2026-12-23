"""Production reminder: the evaluation super-admin (bootstrap_superadmin) must be deleted."""

from django.conf import settings
from django.core.checks import Error, Warning, register
from django.db import DatabaseError


def bootstrap_admin_exists() -> bool:
    from apps.accounts.management.commands.bootstrap_superadmin import bootstrap_phone
    from apps.accounts.models import User

    try:
        phone = bootstrap_phone()
        return bool(phone) and User.objects.filter(phone=phone, is_superuser=True).exists()
    except (DatabaseError, ValueError, Exception):
        return False


@register(deploy=True)
def bootstrap_admin(app_configs, **kwargs):
    if settings.DEBUG or not bootstrap_admin_exists():
        return []
    return [
        Warning(
            "Le super-admin d'évaluation (BOOTSTRAP_ADMIN_PHONE) existe encore.",
            hint="Créez votre propre super-admin (make admin), puis : python manage.py bootstrap_superadmin --delete",
            id="security.W101",
        )
    ]


@register(deploy=True)
def billing_development_aids(app_configs, **kwargs):
    """A paid plan for free (demo switch) or a forgeable payment (sandbox) must never reach production."""
    if settings.DEBUG:
        return []
    errors = []
    if getattr(settings, "BILLING_DEMO_MODE", False):
        errors.append(
            Error(
                "BILLING_DEMO_MODE est actif hors DEBUG : n'importe quel pro obtient une offre payante sans payer.",
                hint="Retirez BILLING_DEMO_MODE du .env de production.",
                id="security.E102",
            )
        )
    if getattr(settings, "BILLING_SANDBOX_ENABLED", False):
        errors.append(
            Error(
                "BILLING_SANDBOX_ENABLED est actif hors DEBUG : le simulateur accepte des paiements signés localement.",
                hint="Retirez BILLING_SANDBOX_ENABLED du .env de production.",
                id="security.E103",
            )
        )
    return errors
