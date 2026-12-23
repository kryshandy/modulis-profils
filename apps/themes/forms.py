"""Customizer form parsing. Validation of the values themselves is done by services.clean_draft()."""

from __future__ import annotations

from django import forms
from django.utils.translation import gettext_lazy as _

from . import manifest, services
from .models import Theme


def palette_from_post(post, theme: Theme, current: dict) -> dict:
    """A chosen preset wins; "custom" (or no preset) takes the five colour inputs."""
    preset = post.get("preset", "custom")
    presets = theme.palette_presets or []
    if preset.isdigit() and int(preset) < len(presets):
        return services.clean_palette(presets[int(preset)], base=services.clean_palette(theme.palette))
    palette = {}
    for key in services.PALETTE_KEYS:
        value = (post.get(f"color_{key}") or "").strip()
        palette[key] = value.upper() if services.is_hex(value) else value  # invalid → refused by clean_draft
    if not any(palette.values()):
        return dict(current)
    return palette


def sections_from_post(post) -> list[dict]:
    # Page builder blocks ("b<id>") are kept too: save_draft drops those that are not the page's own.
    order = [key for key in post.getlist("order") if key in services.SECTION_KEYS or services.is_block_key(key)]
    order = list(dict.fromkeys(order)) or list(services.SECTION_KEYS)
    sections = [{"key": key, "visible": post.get(f"visible_{key}") == "on"} for key in order]
    move = post.get("move", "")
    key, _, direction = move.partition(":")
    keys = [s["key"] for s in sections]
    if key in keys and direction in ("up", "down"):
        i = keys.index(key)
        j = i - 1 if direction == "up" else i + 1
        if 0 <= j < len(sections):
            sections[i], sections[j] = sections[j], sections[i]
    return services.normalize_sections(sections)


def style_options_from_post(post, current: dict | None = None) -> dict[str, str]:
    base = services.clean_style_options(current)
    raw = {}
    for key in services.STYLE_OPTIONS:
        raw[key] = post.get(f"opt_{key}") or base[key]
    return services.clean_style_options(raw)


def draft_from_post(post, theme: Theme, current: dict) -> dict:
    return {
        "palette": palette_from_post(post, theme, current.get("palette") or {}),
        "font_pair": post.get("font_pair") or current.get("font_pair"),
        "corners": post.get("corners") or current.get("corners"),
        "hero_variant": post.get("hero_variant") or current.get("hero_variant"),
        "cta_label": post.get("cta_label", current.get("cta_label", "")),
        # No section list posted (another form of the page): keep the current order and visibility.
        "sections": sections_from_post(post) if post.getlist("order") else current.get("sections"),
        "style_options": style_options_from_post(post, current.get("style_options")),
    }


def preset_index(theme: Theme, palette: dict) -> str:
    """Index of the preset equal to `palette`, else "custom"."""
    for index, preset in enumerate(theme.palette_presets or []):
        if services.clean_palette(preset) == services.clean_palette(palette):
            return str(index)
    return "custom"


class SaveUserTemplateForm(forms.Form):
    name = forms.CharField(
        label=_("Nom du modèle"),
        max_length=manifest.NAME_MAX,
        widget=forms.TextInput(attrs={"placeholder": _("Ex. Mon style atelier")}),
    )
    description = forms.CharField(
        label=_("Description (facultative)"),
        max_length=manifest.DESCRIPTION_MAX,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": _("Couleurs chaudes, grille carrée…")}),
    )
    source = forms.ChoiceField(
        label=_("Source à enregistrer"),
        choices=(("draft", _("Brouillon en cours")), ("live", _("Version actuellement en ligne"))),
        initial="draft",
    )
    include_blocks = forms.BooleanField(
        label=_("Inclure mes blocs texte / FAQ / étapes (sans photos)"),
        required=False,
    )
    is_shared = forms.BooleanField(
        label=_("Autoriser le partage via un code secret (MOD-…)"),
        required=False,
    )


class ImportManifestForm(forms.Form):
    share_code = forms.CharField(
        label=_("Code de modèle partagé (MOD-XXXX-XXXX)"),
        max_length=24,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "MOD-ABCD-EFGH", "autocomplete": "off"}),
    )
    manifest_file = forms.FileField(
        label=_("Fichier modèle (.json, 32 Ko max)"),
        required=False,
        widget=forms.ClearableFileInput(attrs={"accept": ".json,application/json"}),
    )
    manifest_json = forms.CharField(
        label=_("Ou colle le code JSON du modèle"),
        required=False,
        widget=forms.Textarea(attrs={"rows": 6, "placeholder": '{"schema": "modulis-theme/v1", …}'}),
    )
    save_copy = forms.BooleanField(
        label=_("Enregistrer aussi ce modèle dans « Mes modèles »"),
        required=False,
        initial=True,
    )
    apply_blocks = forms.BooleanField(
        label=_("Importer aussi les blocs de départ proposés (si présents)"),
        required=False,
    )

    def clean(self):
        cleaned = super().clean()
        code = (cleaned.get("share_code") or "").strip()
        file_obj = cleaned.get("manifest_file")
        text = (cleaned.get("manifest_json") or "").strip()
        sources = sum(bool(x) for x in (code, file_obj, text))
        if sources == 0:
            raise forms.ValidationError(
                _("Indique un code de partage, choisis un fichier .json ou colle le contenu du modèle.")
            )
        if sources > 1:
            raise forms.ValidationError(_("Choisis une seule méthode à la fois : code, fichier .json ou texte JSON."))
        if file_obj is not None:
            if file_obj.size > manifest.MAX_MANIFEST_BYTES:
                raise forms.ValidationError(_("Le fichier est trop volumineux (32 Ko maximum)."))
            cleaned["raw_bytes"] = file_obj.read(manifest.MAX_MANIFEST_BYTES + 1)
        return cleaned
