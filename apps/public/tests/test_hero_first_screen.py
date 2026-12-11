"""Hero structure of Signature (cover_color) and Carte (card): the person and the main button come first."""

import re

import pytest

from apps.dashboard.tests.helpers import make_image
from apps.profiles import services as profiles
from apps.themes import services as themes
from apps.themes.models import Theme
from tests.factories import ProfileFactory

pytestmark = pytest.mark.django_db


def _theme(layout: str) -> Theme:
    theme = Theme.objects.filter(layout=layout, is_premium=False).first()
    assert theme is not None, layout
    return theme


def _hero(client, profile) -> str:
    html = client.get(f"/{profile.slug}").content.decode()
    return re.search(r'<header class="t-hero profile-head">.*?</header>', html, re.S).group(0), html


def test_signature_portrait_fills_the_slab_instead_of_the_monogram(client):
    profile = ProfileFactory()
    profiles.set_photo(profile, make_image(size=(1200, 1200)))
    themes.assign_theme(profile, _theme("cover_color"))

    hero, html = _hero(client, profile)

    assert "t-sig--portrait" in hero
    slab = re.search(r'<span class="t-sig__slab t-sig__slab--img"><img[^>]*>', hero)
    assert slab, "the portrait must fill the colour slab"
    assert "t-sig__mono" not in hero  # no giant initials over the person
    assert "t-sig__arrow" in hero and "profile-head__photo" not in hero  # the portrait is not shown twice
    assert hero.count("<img") == 1
    # the single hero image is also the one preloaded (LCP)
    slab_src = re.search(r'src="([^"]+)"', slab.group(0)).group(1)
    preload = re.search(r'<link rel="preload" as="image"[^>]*>', html).group(0)
    photo_stem = re.match(r"[0-9a-f]+", slab_src.rsplit("/", 1)[-1]).group(0)  # "<hash>-480.webp" -> "<hash>"
    assert photo_stem in preload and 'sizes="(min-width: 48rem) 27rem, 20rem"' in preload


def test_signature_without_any_photo_keeps_the_monogram(client):
    profile = ProfileFactory(photo="")
    themes.assign_theme(profile, _theme("cover_color"))

    hero, _html = _hero(client, profile)

    assert "t-sig__mono" in hero and "t-sig--portrait" not in hero


def test_carte_main_button_comes_right_after_the_card(client):
    profile = ProfileFactory(whatsapp="+237690000123")
    themes.assign_theme(profile, _theme("card"))

    hero, _html = _hero(client, profile)

    card = re.search(r'<div class="t-card"[^>]*>.*?<span class="t-card__rule"[^>]*></span>\s*</div>', hero, re.S)
    assert card, "the card closes right after its rule"
    assert "t-kicker" not in card.group(0) and "t-actions" not in card.group(0)  # nothing between name and button
    actions, kicker = hero.index('class="t-actions'), hero.index('class="t-kicker')
    assert card.end() < actions < kicker  # card, then the buttons, then the status chips


def test_signature_with_a_cover_preloads_the_cover_not_the_sticker_portrait(client):
    profile = ProfileFactory()
    profiles.set_photo(profile, make_image(size=(1200, 1200)))
    media = profiles.add_media(profile, make_image(size=(1600, 1200)))
    type(profile).objects.filter(pk=profile.pk).update(cover=media)
    profile.refresh_from_db()
    themes.assign_theme(profile, _theme("cover_color"))

    hero, html = _hero(client, profile)

    cover = re.search(r'<img class="t-sig__img"[^>]*>', hero).group(0)
    sticker = re.search(r'<img class="profile-head__photo"[^>]*>', hero).group(0)
    assert 'fetchpriority="high"' in cover and 'fetchpriority="auto"' in sticker  # one high-priority image
    preload = re.search(r'<link rel="preload" as="image"[^>]*>', html).group(0)
    cover_stem = re.match(r"[0-9a-f]+", re.search(r'src="([^"]+)"', cover).group(1).rsplit("/", 1)[-1]).group(0)
    assert cover_stem in preload
