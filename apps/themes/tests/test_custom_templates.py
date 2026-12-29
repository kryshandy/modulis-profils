"""Custom user templates (`modulis-theme/v1`): schema validation, security, style options, import/export, IDOR."""

from __future__ import annotations

import json
from io import StringIO

import pytest
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError, call_command
from django.urls import reverse

from apps.blocks.models import PageBlock
from apps.blocks.services import add_block, update_block
from apps.platform.models import AuditLog, SiteSettings
from apps.platform.services import invalidate
from apps.seo.tests.utils import indexable_profile, jsonld_blocks, meta_content
from apps.themes import manifest, services
from apps.themes.models import ProfileTheme, Theme, UserTemplate

pytestmark = pytest.mark.django_db


def valid_manifest(**overrides) -> dict:
    base = {
        "schema": manifest.SCHEMA_VERSION,
        "name": "Atelier Soleil",
        "description": "Un style chaleureux et net pour artisans.",
        "layout": "editorial",
        "font_pair": "fraunces",
        "corners": "soft",
        "cta_label": "Demander un devis",
        "palette": {
            "primary": "#0A7F7D",
            "accent": "#FD6552",
            "background": "#F7F0E4",
            "surface": "#FFFFFF",
            "text": "#16242C",
        },
        "style_options": {
            "density": "compact",
            "service_card": "lined",
            "gallery_grid": "uniform",
        },
        "sections": [
            {"key": "services", "visible": True},
            {"key": "about", "visible": True},
            {"key": "gallery", "visible": True},
            {"key": "hours", "visible": False},
            {"key": "area", "visible": True},
            {"key": "links", "visible": True},
            {"key": "contact", "visible": True},
        ],
        "starter_blocks": [
            {
                "kind": "steps",
                "style": {"background": "surface", "spacing": "normal"},
                "data": {
                    "title": "Notre méthode",
                    "items": [
                        {"title": "Devis WhatsApp", "text": "Réponse rapide sous 2h."},
                        {"title": "Intervention", "text": "Travail propre et garanti."},
                    ],
                },
            }
        ],
    }
    base.update(overrides)
    return base


@pytest.fixture
def pro(client):
    profile = indexable_profile()
    client.force_login(profile.user)
    return profile


# --- manifest validation & security -----------------------------------------------------------


def test_validate_manifest_accepts_clean_payload_and_normalizes():
    raw = valid_manifest(
        name="  Atelier \x00Soleil  ",
        cta_label="  Prendre   RDV ",
        sections=[{"key": "about", "visible": False}, {"key": "contact", "visible": True}],
    )
    clean = manifest.validate_manifest(raw)
    assert clean["name"] == "Atelier Soleil"
    assert clean["cta_label"] == "Prendre RDV"
    # Locked sections remain visible regardless of manifest input.
    vis = {s["key"]: s["visible"] for s in clean["sections"]}
    assert vis["about"] is True and vis["services"] is True


@pytest.mark.parametrize(
    "bad",
    [
        {"schema": "other/v1", "name": "X"},
        {"schema": manifest.SCHEMA_VERSION, "name": "X", "html": "<script>alert(1)</script>"},
        {"schema": manifest.SCHEMA_VERSION, "name": "X", "custom_css": "body{background:url(evil)}"},
        "not json",
        "[]",
    ],
)
def test_validate_manifest_rejects_unknown_keys_and_malformed_json(bad):
    with pytest.raises(ValidationError):
        manifest.validate_manifest(bad)


def test_validate_manifest_rejects_oversized_payload():
    big = "x" * (manifest.MAX_MANIFEST_BYTES + 100)
    with pytest.raises(ValidationError, match="32 Ko"):
        manifest.validate_manifest(big)


def test_validate_manifest_rejects_css_injection_and_bad_tokens():
    with pytest.raises(ValidationError):
        manifest.validate_manifest(
            valid_manifest(
                palette={
                    "primary": "red;}</style><script>alert(1)</script>",
                    "accent": "#FD6552",
                    "background": "#FFFFFF",
                    "surface": "#FFFFFF",
                    "text": "#16242C",
                }
            )
        )
    with pytest.raises(ValidationError):
        manifest.validate_manifest(valid_manifest(layout="free_html"))
    with pytest.raises(ValidationError):
        manifest.validate_manifest(valid_manifest(font_pair="comic_sans"))
    with pytest.raises(ValidationError):
        manifest.validate_manifest(valid_manifest(style_options={"density": "compact;color:red"}))


def test_validate_manifest_rejects_image_or_javascript_blocks():
    # Blocks requiring binary uploads cannot be smuggled through JSON manifests.
    with pytest.raises(ValidationError):
        manifest.validate_manifest(
            valid_manifest(
                starter_blocks=[{"kind": "text_image", "data": {"title": "Test", "body": "Hello", "side": "right"}}]
            )
        )
    # javascript: URL in banner block is rejected.
    with pytest.raises(ValidationError):
        manifest.validate_manifest(
            valid_manifest(
                starter_blocks=[
                    {
                        "kind": "banner",
                        "data": {
                            "title": "Promo",
                            "text": "Vite",
                            "button_action": "link",
                            "button_label": "Voir",
                            "button_url": "javascript:alert(1)",
                        },
                    }
                ]
            )
        )


def test_imported_extreme_palette_still_passes_wcag_aa():
    extreme = valid_manifest(
        palette={
            "primary": "#FFFF00",
            "accent": "#EEEEEE",
            "background": "#FFFFFF",
            "surface": "#FAFAFA",
            "text": "#E0E0E0",
        }
    )
    clean = manifest.validate_manifest(extreme)
    tokens = services.derive_tokens(clean["palette"])
    assert services.contrast(tokens["text"], tokens["bg"]) >= 4.5
    assert services.contrast(tokens["primary-ink"], tokens["bg"]) >= 4.5
    assert services.contrast(tokens["on-primary"], tokens["primary"]) >= 4.5


# --- style options & rendering invariants -----------------------------------------------------


def test_style_options_saved_in_customizer_and_rendered_on_public_page(client, pro):
    client.post(reverse("themes:use", args=["signature"]))
    response = client.post(
        reverse("themes:customize"),
        {
            "preset": "0",
            "font_pair": "archivo",
            "corners": "rounded",
            "hero_variant": "cover_color",
            "opt_density": "airy",
            "opt_service_card": "lined",
            "opt_gallery_grid": "tiles",
            "opt_bg_pattern": "grid",
            "opt_button_style": "offset",
            "opt_photo_frame": "arch",
            "opt_hero_accent": "minimal",
            "order": list(services.SECTION_KEYS),
            "visible_contact": "on",
        },
        HTTP_X_REQUESTED_WITH="theme-editor",
    )
    assert response.status_code == 200 and response.json()["ok"]
    draft_preview = client.get(response.json()["preview_url"]).content.decode()
    assert (
        "t-dens--airy t-srv--lined t-gal--tiles t-bg--grid t-btn--offset t-frame--arch t-hero--minimal"
    ) in draft_preview
    client.post(reverse("themes:publish"))
    live_html = client.get(f"/{pro.slug}").content.decode()
    assert (
        "t-dens--airy t-srv--lined t-gal--tiles t-bg--grid t-btn--offset t-frame--arch t-hero--minimal"
    ) in live_html
    assert " style=" not in live_html


def test_legacy_v1_manifest_with_minimal_style_options_still_validates():
    minimal = valid_manifest(style_options={"density": "compact", "service_card": "card", "gallery_grid": "uniform"})
    clean = manifest.validate_manifest(minimal)
    assert clean["style_options"]["density"] == "compact"
    assert clean["style_options"]["bg_pattern"] == "plain"
    assert clean["style_options"]["button_style"] == "solid"


# --- export / import / library / anti-IDOR ----------------------------------------------------


def test_export_import_preview_and_publish_roundtrip(client, pro):
    # Add a renderable FAQ block to verify starter_blocks export/import too.
    block = add_block(pro, "faq")
    update_block(
        block,
        {"f_title": "Questions", "i0_q": "Délai ?", "i0_a": "24h à Douala.", "s_background": "auto"},
        {},
    )
    export_resp = client.get(reverse("themes:export_template"))
    assert export_resp.status_code == 200
    assert "attachment" in export_resp["Content-Disposition"]
    assert "no-store" in export_resp["Cache-Control"]
    exported = json.loads(export_resp.content.decode())
    assert exported["schema"] == manifest.SCHEMA_VERSION
    assert exported["starter_blocks"][0]["kind"] == "faq"

    # Import onto a second user's page via uploaded .json file.
    other = indexable_profile(display_name="Paul Mbarga")
    client.force_login(other.user)
    upload = SimpleUploadedFile("style.json", export_resp.content, content_type="application/json")
    resp = client.post(
        reverse("themes:import_template"),
        {"manifest_file": upload, "save_copy": "on", "apply_blocks": "on"},
    )
    assert resp.status_code == 302 and resp["Location"] == reverse("themes:customize")
    assert UserTemplate.objects.filter(owner=other.user).count() == 1
    assert PageBlock.objects.filter(profile=other, kind="faq").count() == 1

    # Preview and publish preserve SEO invariants & zero XSS.
    preview_html = client.get(reverse("themes:draft_preview")).content.decode()
    assert "Questions" in preview_html and " style=" not in preview_html
    client.post(reverse("themes:publish"))
    live = client.get(f"/{other.slug}").content.decode()
    assert live.count("<h1") == 1
    assert meta_content(live, "name", "robots").startswith("index")
    assert jsonld_blocks(live)


def test_import_via_pasted_json_and_xss_rejected(client, pro):
    bad = json.dumps(valid_manifest(name="<script>x</script>", cta_label="</script><script>x</script>"))
    # Unknown key is rejected outright; text fields are plain-text escaped, never executed.
    resp = client.post(
        reverse("themes:import_template"),
        {"manifest_json": json.dumps({"schema": manifest.SCHEMA_VERSION, "name": "Test", "evil": 1})},
    )
    assert resp.status_code == 400
    assert "Propriété non autorisée" in resp.content.decode()

    resp_ok = client.post(reverse("themes:import_template"), {"manifest_json": bad, "save_copy": "on"})
    assert resp_ok.status_code == 302
    preview = client.get(reverse("themes:draft_preview")).content.decode()
    assert "<script>x</script>" not in preview
    assert "&lt;/script&gt;&lt;script&gt;x&lt;/script&gt;" in preview
    lib_html = client.get(reverse("themes:my_templates")).content.decode()
    assert "<script>x</script>" not in lib_html
    assert "&lt;script&gt;x&lt;/script&gt;" in lib_html
    assert "Éditorial — serif magazine" in lib_html
    assert ">editorial<" not in lib_html


def test_share_code_privacy_and_anti_idor(client, pro):
    resp = client.post(
        reverse("themes:my_templates"),
        {"name": "Mon secret", "source": "draft", "include_blocks": "", "is_shared": ""},
    )
    assert resp.status_code == 302
    tpl = UserTemplate.objects.get(owner=pro.user)
    assert tpl.is_shared is False and tpl.share_code.startswith("MOD-")

    other = indexable_profile(display_name="Autre Pro")
    client.force_login(other.user)

    # Another user cannot manage or apply a foreign template, nor import via share_code when private.
    assert client.post(reverse("themes:use_my_template", args=[tpl.pk])).status_code == 302
    assert not ProfileTheme.objects.filter(profile=other).exists()
    assert client.post(reverse("themes:toggle_my_template_share", args=[tpl.pk])).status_code == 404
    assert client.post(reverse("themes:delete_my_template", args=[tpl.pk])).status_code == 404
    resp_priv = client.post(reverse("themes:import_template"), {"share_code": tpl.share_code})
    assert resp_priv.status_code == 400
    assert "Aucun modèle partagé" in resp_priv.content.decode()

    # Owner turns sharing ON -> now other user can import via share code!
    client.force_login(pro.user)
    assert client.post(reverse("themes:toggle_my_template_share", args=[tpl.pk])).status_code == 302
    assert client.post(reverse("themes:use_my_template", args=[tpl.pk])).status_code == 302
    client.force_login(other.user)
    resp_shared = client.post(reverse("themes:import_template"), {"share_code": tpl.share_code.lower()})
    assert resp_shared.status_code == 302
    assert ProfileTheme.objects.filter(profile=other).exists()
    assert AuditLog.objects.filter(action="user_template.import_code", target=tpl.share_code).exists()

    # Owner can view library/import pages (no inline script/style) and delete own template.
    client.force_login(pro.user)
    for url_name in ("themes:my_templates", "themes:import_template"):
        page = client.get(reverse(url_name))
        assert page.status_code == 200
        assert " style=" not in page.content.decode()
    assert client.post(reverse("themes:delete_my_template", args=[tpl.pk])).status_code == 302
    assert not UserTemplate.objects.filter(pk=tpl.pk).exists()


def test_user_template_quota_and_feature_toggle(client, pro):
    for i in range(manifest.MAX_USER_TEMPLATES):
        manifest.save_user_template(pro.user, pro, name=f"Style {i}")
    with pytest.raises(ValidationError, match="limite"):
        manifest.save_user_template(pro.user, pro, name="Trop")

    obj, _ = SiteSettings.objects.get_or_create(pk=1)
    obj.themes_enabled = False
    obj.save()
    invalidate()
    assert client.post(reverse("themes:import_template"), {"manifest_json": "{}"}).status_code == 302


def test_reserved_theme_codes_include_custom_template_routes():
    assert {"importer", "exporter", "mes-modeles"} <= services.RESERVED_CODES
    assert not {t.code for t in Theme.objects.all()} & services.RESERVED_CODES


def test_locked_premium_theme_links_point_to_billing(client, pro):
    premium_theme = Theme.objects.filter(is_active=True, is_premium=True).first()
    assert premium_theme is not None
    billing_url = reverse("dashboard:billing")

    for url in (reverse("themes:gallery"), reverse("themes:detail", args=[premium_theme.code])):
        html = client.get(url).content.decode()
        assert billing_url in html
        assert "#offre" not in html


# --- dev validation management command --------------------------------------------------------


def test_validate_theme_manifest_command_runs_cleanly(tmp_path, pro):
    good_file = tmp_path / "good.json"
    good_file.write_text(json.dumps(valid_manifest()), encoding="utf-8")
    out = StringIO()
    call_command("validate_theme_manifest", str(good_file), render_slug=pro.slug, stdout=out)
    text = out.getvalue()
    assert "OK : Atelier Soleil" in text
    assert "contraste AA" in text
    assert "rendu vérifié" in text

    bad_file = tmp_path / "bad.json"
    bad_file.write_text(json.dumps({"schema": "bad"}), encoding="utf-8")
    with pytest.raises(CommandError, match="Manifeste invalide"):
        call_command("validate_theme_manifest", str(bad_file))
