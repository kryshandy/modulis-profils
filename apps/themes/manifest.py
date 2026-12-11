"""Declarative user templates (`modulis-theme/v1`): validation, export, import and safe sharing.

Security guarantees:
- Strictly declarative JSON only: no HTML, no free CSS, no scripts, no remote image paths.
- Strict key whitelists, bounded payload sizes (MAX_MANIFEST_BYTES) and bounded block counts.
- All colours pass through `services.clean_palette` / `derive_tokens` (WCAG AA contrast).
- All starter blocks are validated and created exclusively through `apps.blocks.services`.
- User templates are strictly scoped to `owner` (no IDOR); cross-user import requires `is_shared=True`.
"""

from __future__ import annotations

import json
import secrets
from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils.translation import gettext as _

from apps.blocks import services as block_services
from apps.platform import services as platform
from apps.profiles.models import Profile

from . import services
from .models import ProfileTheme, Theme, UserTemplate

SCHEMA_VERSION = "modulis-theme/v1"
MAX_MANIFEST_BYTES = 32 * 1024
MAX_USER_TEMPLATES = 20
MAX_STARTER_BLOCKS = 6
NAME_MAX = 60
DESCRIPTION_MAX = 240
SHARE_CODE_ALPHABET = settings.CARD_CODE_ALPHABET
SHARE_CODE_LEN = 8

ALLOWED_MANIFEST_KEYS = frozenset(
    {
        "schema",
        "name",
        "description",
        "layout",
        "font_pair",
        "corners",
        "cta_label",
        "palette",
        "style_options",
        "sections",
        "starter_blocks",
    }
)


def generate_share_code() -> str:
    raw = "".join(secrets.choice(SHARE_CODE_ALPHABET) for _ in range(SHARE_CODE_LEN))
    return f"MOD-{raw[:4]}-{raw[4:]}"


def normalize_share_code(code: str) -> str:
    cleaned = "".join(ch for ch in (code or "").upper() if ch.isalnum())
    if cleaned.startswith("MOD") and len(cleaned) == 3 + SHARE_CODE_LEN:
        cleaned = cleaned[3:]
    if len(cleaned) == SHARE_CODE_LEN:
        return f"MOD-{cleaned[:4]}-{cleaned[4:]}"
    return (code or "").strip().upper()


def _parse_raw_json(raw: bytes | str | dict) -> dict[str, Any]:
    if isinstance(raw, dict):
        if len(json.dumps(raw, ensure_ascii=False).encode("utf-8")) > MAX_MANIFEST_BYTES:
            raise ValidationError(_("Le fichier de modèle est trop volumineux (32 Ko maximum)."))
        return raw
    if isinstance(raw, bytes):
        if len(raw) > MAX_MANIFEST_BYTES:
            raise ValidationError(_("Le fichier de modèle est trop volumineux (32 Ko maximum)."))
        try:
            raw = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValidationError(_("Le fichier doit être encodé en UTF-8.")) from exc
    if not isinstance(raw, str):
        raise ValidationError(_("Format de modèle invalide."))
    if len(raw.encode("utf-8")) > MAX_MANIFEST_BYTES:
        raise ValidationError(_("Le modèle est trop volumineux (32 Ko maximum)."))
    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, ValueError) as exc:
        raise ValidationError(_("Ce fichier n'est pas un JSON valide.")) from exc
    if not isinstance(parsed, dict):
        raise ValidationError(_("Le modèle doit être un objet JSON."))
    return parsed


def _validate_style_options(raw_options: object) -> dict[str, str]:
    if raw_options is None:
        return dict(services.STYLE_DEFAULTS)
    if not isinstance(raw_options, dict):
        raise ValidationError(_("Les options de style du modèle sont invalides."))
    unknown = set(raw_options) - set(services.STYLE_OPTIONS)
    if unknown:
        raise ValidationError(_("Option de style inconnue : %(name)s.") % {"name": sorted(unknown)[0]})
    cleaned = {}
    for key, choices in services.STYLE_OPTIONS.items():
        allowed = {code for code, _label in choices}
        value = raw_options.get(key, services.STYLE_DEFAULTS[key])
        if not isinstance(value, str) or value not in allowed:
            raise ValidationError(_("Valeur invalide pour l'option « %(name)s ».") % {"name": key})
        cleaned[key] = value
    return cleaned


def _validate_sections(raw_sections: object) -> list[dict]:
    if raw_sections is None:
        return services.normalize_sections(list(services.SECTION_KEYS))
    if not isinstance(raw_sections, list):
        raise ValidationError(_("La liste des sections du modèle est invalide."))
    filtered = []
    for item in raw_sections:
        if isinstance(item, dict):
            key = item.get("key")
            visible = item.get("visible", True)
            if not isinstance(visible, bool):
                raise ValidationError(_("Visibilité de section invalide dans le modèle."))
        elif isinstance(item, str):
            key, visible = item, True
        else:
            raise ValidationError(_("Entrée de section invalide dans le modèle."))
        if key in services.SECTION_KEYS:
            filtered.append({"key": key, "visible": visible})
    return services.normalize_sections(filtered)


def validate_manifest(raw: bytes | str | dict) -> dict[str, Any]:
    """Validate and normalize a `modulis-theme/v1` manifest. Raises ValidationError on any invalid data."""
    data = _parse_raw_json(raw)
    unknown = set(data) - ALLOWED_MANIFEST_KEYS
    if unknown:
        raise ValidationError(_("Propriété non autorisée dans le modèle : %(key)s.") % {"key": sorted(unknown)[0]})
    if data.get("schema") != SCHEMA_VERSION:
        raise ValidationError(_("Format non reconnu : le champ « schema » doit valoir « modulis-theme/v1 »."))

    name = block_services.clean_line(data.get("name", ""))[:NAME_MAX]
    if not name:
        raise ValidationError(_("Le modèle doit contenir un nom."))
    description = block_services.clean_line(data.get("description", ""))[:DESCRIPTION_MAX]

    layout = data.get("layout")
    if layout not in services.LAYOUTS:
        raise ValidationError(_("Mise en page inconnue dans le modèle."))
    font_pair = data.get("font_pair")
    if font_pair not in services.FONT_PAIRS:
        raise ValidationError(_("Typographie inconnue dans le modèle."))
    corners = data.get("corners")
    if corners not in services.CORNERS:
        raise ValidationError(_("Style d'angles inconnu dans le modèle."))
    cta_label = block_services.clean_line(data.get("cta_label", ""))
    if len(cta_label) > services.CTA_MAX:
        raise ValidationError(_("Le texte du bouton doit faire %(n)d caractères au plus.") % {"n": services.CTA_MAX})

    raw_palette = data.get("palette")
    if not isinstance(raw_palette, dict):
        raise ValidationError(_("Palette de couleurs manquante ou invalide."))
    unknown_colors = set(raw_palette) - set(services.PALETTE_KEYS)
    if unknown_colors:
        raise ValidationError(_("Couleur inconnue dans la palette."))
    if any(not services.is_hex(raw_palette.get(k)) for k in services.PALETTE_KEYS):
        raise ValidationError(_("Toutes les couleurs de la palette doivent être au format #RRGGBB."))
    palette = services.clean_palette(raw_palette)

    style_options = _validate_style_options(data.get("style_options"))
    sections = _validate_sections(data.get("sections"))

    raw_blocks = data.get("starter_blocks")
    if raw_blocks is None:
        raw_blocks = []
    if not isinstance(raw_blocks, list) or len(raw_blocks) > MAX_STARTER_BLOCKS:
        raise ValidationError(_("Un modèle peut contenir au plus %(n)d blocs de départ.") % {"n": MAX_STARTER_BLOCKS})
    starter_blocks = [block_services.clean_manifest_block(item) for item in raw_blocks]

    return {
        "schema": SCHEMA_VERSION,
        "name": name,
        "description": description,
        "layout": layout,
        "font_pair": font_pair,
        "corners": corners,
        "cta_label": cta_label,
        "palette": palette,
        "style_options": style_options,
        "sections": sections,
        "starter_blocks": starter_blocks,
    }


def export_manifest(
    profile: Profile,
    *,
    source: str = "live",
    include_blocks: bool = True,
    name: str = "",
    description: str = "",
) -> dict[str, Any]:
    """Export `profile`'s live or draft theme configuration as a clean `modulis-theme/v1` manifest."""
    resolved = services.resolve(profile, source if source in ("live", "draft") else "live")
    clean_name = (
        block_services.clean_line(name)[:NAME_MAX] or f"{profile.display_name} · {resolved.theme.name}"[:NAME_MAX]
    )
    clean_desc = (
        block_services.clean_line(description)[:DESCRIPTION_MAX] or resolved.theme.description[:DESCRIPTION_MAX]
    )
    sections = [
        {"key": s["key"], "visible": bool(s["visible"])} for s in resolved.sections if s["key"] in services.SECTION_KEYS
    ]
    blocks = block_services.export_manifest_blocks(profile)[:MAX_STARTER_BLOCKS] if include_blocks else []
    manifest = {
        "schema": SCHEMA_VERSION,
        "name": clean_name,
        "description": clean_desc,
        "layout": resolved.layout,
        "font_pair": resolved.font_pair,
        "corners": resolved.corners,
        # only a button the pro wrote; a default one would wrongly read as a choice on another trade's page
        "cta_label": "" if resolved.cta_label == services.default_cta(resolved.theme, profile) else resolved.cta_label,
        "palette": services.clean_palette(resolved.palette),
        "style_options": services.clean_style_options(resolved.style_options),
        "sections": services.normalize_sections(sections),
        "starter_blocks": blocks,
    }
    return validate_manifest(manifest)


def _base_theme_for_layout(layout: str) -> Theme:
    return (
        Theme.objects.filter(layout=layout, is_active=True, is_premium=False).order_by("order").first()
        or services.default_theme()
    )


@transaction.atomic
def apply_manifest(profile: Profile, raw_manifest: bytes | str | dict, *, apply_blocks: bool = False) -> ProfileTheme:
    """Validate `raw_manifest`, save it to `profile`'s draft, and optionally add starter blocks."""
    if not services.themes_enabled():
        raise services.ThemeError(_("Le choix des modèles est momentanément indisponible."))
    manifest = validate_manifest(raw_manifest)
    base_theme = _base_theme_for_layout(manifest["layout"])
    draft_data = {
        "palette": manifest["palette"],
        "font_pair": manifest["font_pair"],
        "corners": manifest["corners"],
        "hero_variant": manifest["layout"],
        "cta_label": manifest["cta_label"],
        "sections": manifest["sections"],
        "style_options": manifest["style_options"],
    }
    pt = services.save_draft_for_theme(profile, base_theme, draft_data)
    if apply_blocks and manifest["starter_blocks"]:
        block_services.create_blocks_from_manifest(profile, manifest["starter_blocks"])
    return pt


@transaction.atomic
def save_user_template(
    user,
    profile: Profile,
    *,
    name: str,
    description: str = "",
    source: str = "draft",
    include_blocks: bool = False,
    is_shared: bool = False,
) -> UserTemplate:
    """Save `profile`'s current design into `user`'s personal template library."""
    if not services.themes_enabled():
        raise services.ThemeError(_("Le choix des modèles est momentanément indisponible."))
    clean_name = block_services.clean_line(name)[:NAME_MAX]
    if not clean_name:
        raise ValidationError(_("Donne un nom à ton modèle personnalisé."))
    existing = list(UserTemplate.objects.select_for_update().filter(owner=user).values_list("pk", flat=True))
    if len(existing) >= MAX_USER_TEMPLATES:
        raise ValidationError(
            _(
                "Tu as atteint la limite de %(n)d modèles personnalisés. "
                "Supprimes-en un avant d'en enregistrer un autre."
            )
            % {"n": MAX_USER_TEMPLATES}
        )
    manifest = export_manifest(
        profile,
        source=source,
        include_blocks=include_blocks,
        name=clean_name,
        description=description,
    )
    for _attempt in range(5):
        code = generate_share_code()
        try:
            with transaction.atomic():
                tpl = UserTemplate.objects.create(
                    owner=user,
                    name=manifest["name"],
                    description=manifest["description"],
                    share_code=code,
                    is_shared=bool(is_shared),
                    manifest=manifest,
                )
        except IntegrityError:
            continue
        platform.audit(user, "user_template.create", tpl.share_code, name=tpl.name, shared=tpl.is_shared)
        return tpl
    raise RuntimeError("could not generate a unique template share code")  # pragma: no cover


@transaction.atomic
def import_user_template(
    profile: Profile,
    raw_manifest: bytes | str | dict,
    *,
    save_copy: bool = False,
    apply_blocks: bool = False,
) -> tuple[ProfileTheme, UserTemplate | None]:
    """Import a JSON manifest onto `profile`'s draft, optionally saving a copy in the user's library."""
    manifest = validate_manifest(raw_manifest)
    pt = apply_manifest(profile, manifest, apply_blocks=apply_blocks)
    saved = None
    if save_copy:
        existing_count = UserTemplate.objects.select_for_update().filter(owner=profile.user).count()
        if existing_count >= MAX_USER_TEMPLATES:
            raise ValidationError(
                _("Tu as déjà %(n)d modèles enregistrés : impossible d'en ajouter un autre à ta bibliothèque.")
                % {"n": MAX_USER_TEMPLATES}
            )
        for _attempt in range(5):
            code = generate_share_code()
            try:
                with transaction.atomic():
                    saved = UserTemplate.objects.create(
                        owner=profile.user,
                        name=manifest["name"],
                        description=manifest["description"],
                        share_code=code,
                        is_shared=False,
                        manifest=manifest,
                    )
            except IntegrityError:
                continue
            break
    platform.audit(profile.user, "user_template.import", f"/{profile.slug}", saved=bool(saved), blocks=apply_blocks)
    return pt, saved


def use_user_template(profile: Profile, template_id: int, *, apply_blocks: bool = False) -> ProfileTheme:
    """Apply a template belonging strictly to `profile.user` (anti-IDOR)."""
    tpl = UserTemplate.objects.filter(pk=template_id, owner=profile.user).first()
    if tpl is None:
        raise services.ThemeError(_("Modèle personnalisé introuvable."))
    return apply_manifest(profile, tpl.manifest, apply_blocks=apply_blocks)


def import_by_share_code(
    profile: Profile, share_code: str, *, apply_blocks: bool = False
) -> tuple[ProfileTheme, UserTemplate]:
    """Import a shared template by its `MOD-XXXX-XXXX` code (or one owned by the same user)."""
    code = normalize_share_code(share_code)
    tpl = UserTemplate.objects.filter(share_code=code, owner__is_active=True).first()
    if tpl is None or (not tpl.is_shared and tpl.owner_id != profile.user_id):
        raise ValidationError(_("Aucun modèle partagé ne correspond à ce code."))
    pt = apply_manifest(profile, tpl.manifest, apply_blocks=apply_blocks)
    platform.audit(profile.user, "user_template.import_code", code, profile=f"/{profile.slug}")
    return pt, tpl


def toggle_template_share(user, template_id: int) -> UserTemplate | None:
    tpl = UserTemplate.objects.filter(pk=template_id, owner=user).first()
    if tpl is None:
        return None
    tpl.is_shared = not tpl.is_shared
    tpl.save(update_fields=["is_shared", "updated_at"])
    platform.audit(user, "user_template.share_toggle", tpl.share_code, shared=tpl.is_shared)
    return tpl


def delete_user_template(user, template_id: int) -> bool:
    tpl = UserTemplate.objects.filter(pk=template_id, owner=user).first()
    if tpl is None:
        return False
    code = tpl.share_code
    tpl.delete()
    platform.audit(user, "user_template.delete", code)
    return True
