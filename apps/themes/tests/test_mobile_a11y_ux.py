"""Regression tests for accessibility, HTML semantics, and mobile UX/typography fixes."""

import re
from pathlib import Path

import pytest
from django.contrib.staticfiles import finders
from django.urls import reverse

from apps.blocks import services as block_services
from apps.core.models import City
from apps.seo.tests.utils import indexable_profile
from apps.themes import services as theme_services
from apps.themes.models import Theme

pytestmark = pytest.mark.django_db

INLINE_SCRIPT_RE = re.compile(r"<script(?![^>]*\bsrc=)(?![^>]*application/ld\+json)[^>]*>", re.I)


def test_faq_questions_are_real_h3_headings(client):
    """HTML allows heading content in <summary>; a real <h3> keeps FAQ questions in the page outline
    (search engines ignore role="heading", and summary's button role overrides it for screen readers)."""
    profile = indexable_profile()
    b = block_services.add_block(profile, "faq")
    errors = block_services.update_block(
        b, {"f_title": "Questions fréquentes", "i0_q": "Intervention rapide ?", "i0_a": "Oui, sous 2 heures."}, {}
    )
    assert not errors

    html = client.get(f"/{profile.slug}").content.decode()
    faq_html = re.search(r'<div class="t-faq">.*?</div>\s*</section>', html, re.S).group(0)
    assert '<h3 class="t-faq__qt">Intervention rapide ?</h3>' in faq_html
    assert 'role="heading"' not in faq_html


def test_dashboard_more_summary_never_has_aria_current(logged_client, profile):
    for url in (
        reverse("dashboard:cards"),
        reverse("dashboard:settings"),
        reverse("dashboard:help"),
        reverse("themes:gallery"),
    ):
        html = logged_client.get(url).content.decode()
        summary = re.search(r"<details class=\"more\">\s*<summary[^>]*>", html).group(0)
        assert "aria-current" not in summary, url
        sheet = re.search(r'<div class="more__sheet">.*?</div>', html, re.S).group(0)
        assert 'aria-current="page"' in sheet, url


def test_public_main_has_tabindex_for_skip_link(client):
    profile = indexable_profile()
    for path in ("/", f"/{profile.slug}"):
        html = client.get(path).content.decode()
        assert '<main id="main" class="page" tabindex="-1">' in html


def test_customizer_has_mobile_preview_jump_link_and_csp_clean(logged_client, profile):
    theme_services.start_with_theme(profile, Theme.objects.get(code="signature"))
    response = logged_client.get(reverse("themes:customize"))
    assert response.status_code == 200
    html = response.content.decode()
    assert 'href="#tm-preview"' in html
    assert "tm-jump-preview" in html
    assert 'class="tm-studio__preview" id="tm-preview" tabindex="-1"' in html
    assert " style=" not in html
    assert not INLINE_SCRIPT_RE.search(html)

    css = Path(finders.find("css/themes/dashboard.css")).read_text(encoding="utf-8")
    assert ".tm-jump-preview" in css
    assert "@media (min-width: 64rem)" in css
    desktop_section = css.split("@media (min-width: 64rem)", 1)[1]
    assert ".tm-jump-preview { display: none; }" in desktop_section


def test_split_photo_city_fact_avoids_midword_hyphenation(client):
    city, _ = City.objects.get_or_create(slug="bafoussam", defaults={"name": "Bafoussam", "country": "CM"})
    profile = indexable_profile(city=city)
    theme_services.assign_theme(profile, Theme.objects.filter(layout="split_photo").first())
    html = client.get(f"/{profile.slug}").content.decode()
    assert "t--split_photo" in html
    assert '<div class="t-fact t-fact--text"><dt>Basé à</dt><dd>Bafoussam</dd></div>' in html
    assert " style=" not in html

    css = Path(finders.find("css/themes/split_photo.css")).read_text(encoding="utf-8")
    assert ".t--split_photo .t-fact--text dd" in css
    assert "hyphens: none" in css
    assert "overflow-wrap: break-word" in css
