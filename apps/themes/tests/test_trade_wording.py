"""The pro's trade, not the theme's art direction, decides section headings and the default button."""

import pytest
from django.urls import reverse

from apps.core.models import Trade
from apps.core.seed import TRADES
from apps.seo.tests.utils import indexable_profile
from apps.themes import services
from apps.themes.models import ProfileTheme, Theme
from tests.factories import ProfileFactory, TradeFactory

pytestmark = pytest.mark.django_db


def _restaurant_theme() -> Theme:
    # free, and its button differs from the family default, so tests tell the two apart
    theme = (
        Theme.objects.filter(category="restauration", is_premium=False, is_active=True)
        .exclude(cta_label__in=["", str(services.CATEGORY_CTA["restauration"])])
        .order_by("code")
        .first()
    )
    assert theme is not None
    return theme


def _restaurateur() -> Trade:
    return TradeFactory(
        name="Restaurateur",
        name_feminine="Restauratrice",
        slug="restaurateur",
        plural_slug="restaurants",
        plural_name="Restaurants",
        schema_type="Restaurant",
    )


def _page(client, profile) -> str:
    response = client.get(f"/{profile.slug}")
    assert response.status_code == 200
    return response.content.decode()


def test_every_seeded_trade_has_a_known_family_with_a_default_button():
    categories = set(Theme.Category.values)
    for row in TRADES:
        slug = row[3]
        assert services.TRADE_CATEGORIES.get(slug) in categories, slug
    assert set(services.TRADE_CATEGORIES.values()) <= categories
    assert set(services.CATEGORY_CTA) == categories  # every family, universel included, has a button


def test_plumber_on_the_restaurant_look_keeps_trade_wording(client):
    theme = _restaurant_theme()
    plumber = indexable_profile()  # complete page (services shown); factory trade: plombier
    services.assign_theme(plumber, theme)

    html = _page(client, plumber)

    assert "La carte" not in html and theme.cta_label not in html
    assert "Prestations" in html
    assert "Demander un devis" in html


def test_restaurateur_on_the_restaurant_look_gets_the_theme_wording(client):
    theme = _restaurant_theme()
    chef = indexable_profile(trade=_restaurateur())
    services.assign_theme(chef, theme)

    html = _page(client, chef)

    assert "La carte" in html
    assert theme.cta_label in html


def test_already_published_theme_default_follows_the_trade(client):
    """Pages published before the fix stored the theme's button: it is a default, not the pro's choice."""
    theme = _restaurant_theme()
    plumber = ProfileFactory()
    services.assign_theme(plumber, theme)
    ProfileTheme.objects.filter(profile=plumber).update(cta_label=theme.cta_label)

    html = _page(client, plumber)

    assert theme.cta_label not in html and "Demander un devis" in html


def test_a_button_written_by_the_pro_is_never_replaced(client):
    theme = _restaurant_theme()
    plumber = ProfileFactory()
    services.assign_theme(plumber, theme)
    ProfileTheme.objects.filter(profile=plumber).update(cta_label="Dépannage 24 h/24")

    assert "Dépannage 24 h/24" in _page(client, plumber)


def test_trade_unknown_to_the_mapping_gets_neutral_wording():
    florist = TradeFactory(
        name="Fleuriste", slug="fleuriste", plural_slug="fleuristes", plural_name="Fleuristes", schema_type="Florist"
    )
    profile = ProfileFactory(trade=florist)
    theme = _restaurant_theme()

    assert services.page_category(profile, theme) == services.UNIVERSAL_CATEGORY
    assert services.default_cta(theme, profile) == "Prendre contact"
    assert services.section_label("services", services.page_category(profile, theme)) == "Prestations"


def test_without_a_trade_the_theme_family_is_kept():
    profile = ProfileFactory(trade=None, custom_title="Cuisine maison")
    theme = _restaurant_theme()

    assert services.page_category(profile, theme) == "restauration"
    assert services.default_cta(theme, profile) == theme.cta_label


def test_choosing_a_theme_drafts_the_trade_button_and_editor_shows_it(client):
    theme = _restaurant_theme()
    plumber = ProfileFactory()
    client.force_login(plumber.user)

    pt = services.start_with_theme(plumber, theme)
    assert pt.draft["cta_label"] == ""  # "" = the default button, resolved for the trade at display time

    html = client.get(reverse("themes:customize")).content.decode()
    assert 'value="Demander un devis"' in html
    assert "La carte" not in html


def test_saving_the_editor_untouched_keeps_the_button_a_default():
    """Otherwise the pre-filled label would be stored and frozen: it would no longer follow a trade change."""
    theme = _restaurant_theme()
    plumber = ProfileFactory()
    services.start_with_theme(plumber, theme)
    draft = services.current_draft(plumber)

    pt = services.save_draft(plumber, {**draft, "cta_label": "Demander un devis"})
    assert pt.draft["cta_label"] == ""
    pt = services.save_draft(plumber, {**draft, "cta_label": "Dépannage 24 h/24"})
    assert pt.draft["cta_label"] == "Dépannage 24 h/24"


def test_exported_manifest_carries_only_a_button_written_by_the_pro():
    from apps.themes import manifest

    theme = _restaurant_theme()
    plumber = ProfileFactory()
    services.assign_theme(plumber, theme)
    assert manifest.export_manifest(plumber, include_blocks=False)["cta_label"] == ""

    ProfileTheme.objects.filter(profile=plumber).update(cta_label="Dépannage 24 h/24")
    assert manifest.export_manifest(plumber, include_blocks=False)["cta_label"] == "Dépannage 24 h/24"


def test_button_follows_a_trade_change_after_the_theme_was_chosen(client):
    theme = _restaurant_theme()
    pro = indexable_profile()  # plombier
    services.assign_theme(pro, theme)
    assert "Demander un devis" in _page(client, pro)

    coiffeur = TradeFactory(
        name="Coiffeur", slug="coiffeur", plural_slug="coiffeurs", plural_name="Coiffeurs", schema_type="HairSalon"
    )
    type(pro).objects.filter(pk=pro.pk).update(trade=coiffeur)
    pro.refresh_from_db()

    html = _page(client, pro)
    assert "Prendre rendez-vous" in html and "Demander un devis" not in html
    assert "Soins et tarifs" in html  # headings and button move together


def test_universal_theme_keeps_its_own_neutral_button():
    theme = Theme.objects.filter(category=services.UNIVERSAL_CATEGORY).exclude(cta_label="").first()
    plumber = ProfileFactory()

    assert services.default_cta(theme, plumber) == theme.cta_label


def test_the_theme_label_typed_on_purpose_by_another_trade_is_kept():
    theme = _restaurant_theme()
    plumber = ProfileFactory()
    services.start_with_theme(plumber, theme)
    draft = services.current_draft(plumber)

    pt = services.save_draft(plumber, {**draft, "cta_label": theme.cta_label})

    assert pt.draft["cta_label"] == theme.cta_label


def test_editor_save_then_trade_change_full_scenario(client):
    """Choose a theme, save the editor untouched, publish, change trade: the button follows."""
    theme = _restaurant_theme()
    pro = indexable_profile()  # plombier
    client.force_login(pro.user)
    services.start_with_theme(pro, theme)
    draft = services.current_draft(pro)
    shown = services.effective_cta(theme, draft.get("cta_label") or "", pro)
    services.save_draft(pro, {**draft, "cta_label": shown})  # what the auto-saving editor posts back
    services.publish(pro)
    assert "Demander un devis" in _page(client, pro)

    coiffeur = TradeFactory(
        name="Coiffeur", slug="coiffeur", plural_slug="coiffeurs", plural_name="Coiffeurs", schema_type="HairSalon"
    )
    type(pro).objects.filter(pk=pro.pk).update(trade=coiffeur)
    pro.refresh_from_db()
    assert "Prendre rendez-vous" in _page(client, pro)
