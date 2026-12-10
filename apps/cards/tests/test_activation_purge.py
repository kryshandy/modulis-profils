from datetime import timedelta

import pytest
from django.utils import timezone

from apps.cards.models import CardActivationAttempt
from apps.cards.services import CARD_ACTIVATION_RETENTION_DAYS, purge_old_activation_attempts
from tests.factories import CardFactory

pytestmark = pytest.mark.django_db


def test_card_activation_retention_constant():
    assert CARD_ACTIVATION_RETENTION_DAYS == 90


def test_purge_old_activation_attempts_deletes_only_expired():
    card = CardFactory()
    now = timezone.now()
    old_fail = CardActivationAttempt.objects.create(card=card, ip_hash="old-fail", success=False)
    old_ok = CardActivationAttempt.objects.create(card=card, ip_hash="old-ok", success=True)
    recent_fail = CardActivationAttempt.objects.create(card=card, ip_hash="recent-fail", success=False)
    fresh_ok = CardActivationAttempt.objects.create(card=card, ip_hash="fresh-ok", success=True)

    CardActivationAttempt.objects.filter(pk=old_fail.pk).update(created_at=now - timedelta(days=91))
    CardActivationAttempt.objects.filter(pk=old_ok.pk).update(created_at=now - timedelta(days=95))
    CardActivationAttempt.objects.filter(pk=recent_fail.pk).update(created_at=now - timedelta(days=89))
    CardActivationAttempt.objects.filter(pk=fresh_ok.pk).update(created_at=now - timedelta(days=1))

    deleted = purge_old_activation_attempts()

    assert deleted == 2
    assert not CardActivationAttempt.objects.filter(pk__in=[old_fail.pk, old_ok.pk]).exists()
    assert CardActivationAttempt.objects.filter(pk__in=[recent_fail.pk, fresh_ok.pk]).count() == 2


def test_purge_old_activation_attempts_respects_custom_days_and_now():
    card = CardFactory()
    ref_now = timezone.now()
    expired = CardActivationAttempt.objects.create(card=card, ip_hash="expired", success=False)
    kept = CardActivationAttempt.objects.create(card=card, ip_hash="kept", success=False)

    CardActivationAttempt.objects.filter(pk=expired.pk).update(created_at=ref_now - timedelta(days=31))
    CardActivationAttempt.objects.filter(pk=kept.pk).update(created_at=ref_now - timedelta(days=29))

    assert purge_old_activation_attempts(days=30, now=ref_now) == 1
    assert not CardActivationAttempt.objects.filter(pk=expired.pk).exists()
    assert CardActivationAttempt.objects.filter(pk=kept.pk).exists()
