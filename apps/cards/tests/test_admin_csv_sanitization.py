"""Sanitization tests for CardBatchAdmin CSV Content-Disposition headers."""

import pytest

from apps.cards.admin import CardBatchAdmin
from apps.cards.models import CardBatch

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    ("reference", "expected_filename"),
    [
        ("LOT-2026-01", "lot-LOT-2026-01.csv"),
        ("LOT_2026_02", "lot-LOT_2026_02.csv"),
        ('LOT"2026\r\nX-Injected: evil', "lot-LOT-2026-X-Injected-evil.csv"),
        ('../etc/passwd; filename="evil.exe"', "lot-etc-passwd-filename-evil-exe.csv"),
        ("lot\t\x00\x1f\x7f\u202etest", "lot-lot-test.csv"),
        ('""""\r\n', "lot.csv"),
    ],
)
def test_csv_response_sanitizes_content_disposition_filename(reference, expected_filename):
    batch = CardBatch(reference=reference, quantity=1)
    response = CardBatchAdmin._csv_response(batch, [("ABC1234", "XYZ98765")])
    header = response["Content-Disposition"]
    assert header == f'attachment; filename="{expected_filename}"'
    assert "\r" not in header and "\n" not in header
    assert header.count('"') == 2
    assert response["Cache-Control"] == "no-store"
