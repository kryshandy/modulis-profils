"""Site templates: resolution, validation, colour contrast, draft, publication and indexing.

Public interface (used by apps.public and the dashboard views of this app):
- resolve(profile, source="live" | "draft" | Theme) -> ResolvedTheme   (what a page renders with)
- gallery_themes(profile, category=None), can_use(profile, theme), has_premium(profile)
- start_with_theme(profile, theme), save_draft(profile, data), publish(profile)
- notification_status(profile, since)

Every colour stored or rendered is validated (#RRGGBB only): the generated stylesheet can never carry
anything else than the values below. Text colours are adjusted automatically for WCAG AA contrast.
"""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import DatabaseError, transaction
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from apps.profiles.models import Profile

from .models import ProfileTheme, Theme, UserTemplate

logger = logging.getLogger(__name__)

DEFAULT_THEME_CODE = "signature"
PREMIUM_ENTITLEMENT = "premium_themes"
# Path segments of /espace/modeles/ that can never be a theme code.
RESERVED_CODES = frozenset(
    {"personnaliser", "publier", "en-ligne", "apercu", "utiliser", "importer", "exporter", "mes-modeles"}
)

STYLE_OPTIONS = {
    "bg_pattern": (
        ("plain", gettext_lazy("Uni pur")),
        ("dots", gettext_lazy("Trame studio")),
        ("grid", gettext_lazy("Grille architecte")),
        ("glow", gettext_lazy("Halo d'ambiance")),
        ("stripe", gettext_lazy("Rayures fines")),
    ),
    "button_style": (
        ("solid", gettext_lazy("Plein")),
        ("pill", gettext_lazy("Pilule")),
        ("outline", gettext_lazy("Contour")),
        ("offset", gettext_lazy("Ombre décalée")),
    ),
    "photo_frame": (
        ("theme", gettext_lazy("Du modèle")),
        ("circle", gettext_lazy("Médaillon")),
        ("arch", gettext_lazy("Arche")),
        ("tilted", gettext_lazy("Cadre studio")),
    ),
    "hero_accent": (
        ("standard", gettext_lazy("Équilibré")),
        ("minimal", gettext_lazy("Épuré")),
        ("immersive", gettext_lazy("Signature")),
    ),
    "density": (
        ("compact", gettext_lazy("Compact")),
        ("normal", gettext_lazy("Équilibré")),
        ("airy", gettext_lazy("Aéré")),
    ),
    "service_card": (
        ("card", gettext_lazy("Cartes")),
        ("lined", gettext_lazy("Liste épurée")),
        ("soft", gettext_lazy("Fond doux")),
    ),
    "gallery_grid": (
        ("editorial", gettext_lazy("Éditoriale")),
        ("uniform", gettext_lazy("Grille uniforme")),
        ("tiles", gettext_lazy("Tuiles carrées")),
    ),
}
STYLE_OPTION_LABELS = {
    "bg_pattern": gettext_lazy("Ambiance de fond"),
    "button_style": gettext_lazy("Style des boutons"),
    "photo_frame": gettext_lazy("Cadre photo"),
    "hero_accent": gettext_lazy("Présence de l'en-tête"),
    "density": gettext_lazy("Espacement des sections"),
    "service_card": gettext_lazy("Style des prestations"),
    "gallery_grid": gettext_lazy("Grille de galerie"),
}
STYLE_DEFAULTS = {
    "bg_pattern": "plain",
    "button_style": "solid",
    "photo_frame": "theme",
    "hero_accent": "standard",
    "density": "normal",
    "service_card": "card",
    "gallery_grid": "editorial",
}


def clean_style_options(value) -> dict[str, str]:
    """Return strictly whitelisted style-option keys/values (safe for CSS body classes)."""
    raw = value if isinstance(value, dict) else {}
    cleaned = {}
    for key, choices in STYLE_OPTIONS.items():
        allowed = {code for code, _label in choices}
        candidate = raw.get(key)
        cleaned[key] = candidate if isinstance(candidate, str) and candidate in allowed else STYLE_DEFAULTS[key]
    return cleaned


PALETTE_KEYS = ("primary", "accent", "background", "surface", "text")
SIGNATURE_PALETTE = {
    "primary": "#0A7F7D",
    "accent": "#FD6552",
    "background": "#EEF4F3",
    "surface": "#FFFFFF",
    "text": "#16242C",
}

# --- sections -------------------------------------------------------------------------------

SECTION_KEYS = ("about", "services", "gallery", "hours", "area", "links", "contact")
# Bio and services carry the page's own words (meta description, indexability): always shown.
LOCKED_SECTIONS = frozenset({"about", "services"})
SECTION_LABELS = {
    "about": gettext_lazy("Présentation"),
    "services": gettext_lazy("Prestations"),
    "gallery": gettext_lazy("Réalisations"),
    "hours": gettext_lazy("Horaires"),
    "area": gettext_lazy("Zone et adresse"),
    "links": gettext_lazy("Liens"),
    "contact": gettext_lazy("Contact"),
}
# Headings that read naturally for each trade family (same structure, same SEO).
CATEGORY_LABELS = {
    "restauration": {"services": gettext_lazy("La carte"), "gallery": gettext_lazy("En images")},
    "beaute": {"services": gettext_lazy("Soins et tarifs")},
    "mode": {"services": gettext_lazy("Créations et services"), "gallery": gettext_lazy("Collection")},
    "tech_freelance": {"services": gettext_lazy("Ce que je fais"), "gallery": gettext_lazy("Projets")},
    "sante": {"services": gettext_lazy("Consultations et soins")},
    "conseil_juridique": {"services": gettext_lazy("Domaines d'intervention")},
    "commerce": {"services": gettext_lazy("Produits et services"), "gallery": gettext_lazy("La boutique")},
    "evenementiel_photo": {"services": gettext_lazy("Formules"), "gallery": gettext_lazy("Portfolio")},
    "education": {"services": gettext_lazy("Cours et formations")},
}


def section_label(key: str, category: str = "") -> str:
    return str(CATEGORY_LABELS.get(category, {}).get(key) or SECTION_LABELS[key])


# --- page family: the pro's trade, not the theme, decides headings and the default button ----------
# A theme is an art direction: a plumber may pick the restaurant look without his page saying
# "La carte" or "Réserver une table". Keys are Trade.slug (apps.core.seed); a trade missing here
# (added later in the admin) gets the neutral wording of the "universel" family.
UNIVERSAL_CATEGORY = "universel"
TRADE_CATEGORIES = {
    **dict.fromkeys(
        (
            "plombier",
            "electricien",
            "macon",
            "carreleur",
            "menuisier",
            "peintre",
            "couvreur",
            "serrurier",
            "soudeur",
            "frigoriste",
            "mecanicien",
            "reparateur-telephone",
        ),
        "artisan_btp",
    ),
    "couturier": "mode",
    "coiffeur": "beaute",
    "estheticien": "beaute",
    **dict.fromkeys(("restaurateur", "traiteur", "boulanger"), "restauration"),
    "commercant": "commerce",
    "agent-immobilier": UNIVERSAL_CATEGORY,  # no family fits (not a shop, not legal advice): neutral wording
    "photographe": "evenementiel_photo",
    **dict.fromkeys(("developpeur", "graphiste", "community-manager", "architecte", "traducteur"), "tech_freelance"),
    **dict.fromkeys(("consultant", "comptable", "avocat"), "conseil_juridique"),
    "repetiteur": "education",
    **dict.fromkeys(("medecin", "dentiste"), "sante"),
}
# Default main button per family (the visitor's words: never "ton"/"tu").
CATEGORY_CTA = {
    "artisan_btp": gettext_lazy("Demander un devis"),
    "beaute": gettext_lazy("Prendre rendez-vous"),
    "restauration": gettext_lazy("Commander ou réserver"),
    "mode": gettext_lazy("Commander sur mesure"),
    "tech_freelance": gettext_lazy("Discuter de mon projet"),
    "sante": gettext_lazy("Prendre rendez-vous"),
    "conseil_juridique": gettext_lazy("Demander une consultation"),
    "commerce": gettext_lazy("Commander sur WhatsApp"),
    "evenementiel_photo": gettext_lazy("Réserver une date"),
    "education": gettext_lazy("Réserver un cours"),
    UNIVERSAL_CATEGORY: gettext_lazy("Prendre contact"),
}


def page_category(profile: Profile | None, theme: Theme) -> str:
    """Family whose wording the page uses: the pro's trade; the theme's own family only without a trade."""
    trade = getattr(profile, "trade", None) if profile is not None else None
    if trade is None:
        return theme.category
    return TRADE_CATEGORIES.get(trade.slug, UNIVERSAL_CATEGORY)


def default_cta(theme: Theme, profile: Profile | None = None) -> str:
    """The button a page gets when the pro has not written their own.

    A theme keeps its own button for its trade family, and always when it is a universal theme: its
    neutral wording ("Écrire sur WhatsApp", "Prendre contact"…) is never wrong for any trade.
    """
    category = page_category(profile, theme)
    if theme.cta_label and theme.category in (category, UNIVERSAL_CATEGORY):
        return theme.cta_label
    return str(CATEGORY_CTA.get(category, CATEGORY_CTA[UNIVERSAL_CATEGORY]))


def effective_cta(theme: Theme, label: str, profile: Profile | None) -> str:
    """A label equal to the theme's default was never chosen by the pro (it is copied with the theme):
    it follows the trade like any default. A label of the pro's own is kept as is."""
    label = (label or "").strip()
    if label and label != theme.cta_label:
        return label
    return default_cta(theme, profile) if profile is not None else (label or theme.cta_label or "")


BLOCK_KEY_RE = re.compile(r"^b[1-9]\d{0,9}$")  # page builder blocks (apps.blocks): "b<id>"


def is_block_key(key) -> bool:
    return isinstance(key, str) and bool(BLOCK_KEY_RE.match(key))


def normalize_sections(value, block_keys=None) -> list[dict]:
    """Known keys in the given order (duplicates dropped), missing keys appended; locked ones visible.

    Block keys ("b<id>") are kept where the pro put them. With `block_keys` (the page's existing
    blocks), unknown block keys are dropped and the page's blocks missing from the list are inserted
    just before Contact, so a block can never be lost or point to another page's block.
    """
    allowed = None if block_keys is None else set(block_keys)
    seen: dict[str, bool] = {}
    for item in value if isinstance(value, list) else []:
        if isinstance(item, dict):
            key, visible = item.get("key"), item.get("visible", True)
        else:
            key, visible = item, True
        if key in seen:
            continue
        if key in SECTION_KEYS:
            seen[key] = bool(visible) or key in LOCKED_SECTIONS
        elif is_block_key(key) and (allowed is None or key in allowed):
            seen[key] = bool(visible)
    for key in SECTION_KEYS:
        seen.setdefault(key, True)
    result = [{"key": key, "visible": visible} for key, visible in seen.items()]
    missing = [key for key in (block_keys or ()) if key not in seen]
    if missing:
        at = next((i for i, s in enumerate(result) if s["key"] == "contact"), len(result))
        result[at:at] = [{"key": key, "visible": True} for key in missing]
    return result


# --- fonts, corners, layouts ------------------------------------------------------------------

SYSTEM_STACK = 'system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif'
ARCHIVO_STACK = f'"Archivo", {SYSTEM_STACK}'
# Self-hosted webfonts (SIL OFL 1.1, static/fonts/): `css` declares the faces, `preload` is the display
# face fetched early. A pair never needs more than two font files (public page budget).
# `vary` = font-variation-settings of the big headings (Archivo width axis), "normal" otherwise.
FONT_PAIRS = {
    "archivo": {
        "label": gettext_lazy("Archivo (Modulis)"),
        "head": ARCHIVO_STACK,
        "body": ARCHIVO_STACK,
        "weight": "800",
        "tracking": "-0.035em",
        "vary": '"wdth" 112',
        "webfont": True,
        "css": "css/fonts.css",
        "preload": "fonts/archivo-variable.woff2",
    },
    "fraunces": {
        "label": gettext_lazy("Fraunces (éditorial)"),
        "head": '"Fraunces", "Iowan Old Style", "Palatino Linotype", Georgia, serif',
        "body": ARCHIVO_STACK,
        "weight": "380",
        "tracking": "-0.035em",
        "webfont": True,
        "css": "css/themes/fonts-fraunces.css",
        "preload": "fonts/fraunces-variable-latin.woff2",
    },
    "instrument": {
        "label": gettext_lazy("Instrument Serif (luxe)"),
        "head": '"Instrument Serif", "Iowan Old Style", "Palatino Linotype", Georgia, serif',
        "body": ARCHIVO_STACK,
        "weight": "400",
        "tracking": "-0.02em",
        "webfont": True,
        "css": "css/themes/fonts-instrument.css",
        "preload": "fonts/instrument-serif-latin.woff2",
    },
    "bricolage": {
        "label": gettext_lazy("Bricolage (studio)"),
        "head": f'"Bricolage Grotesque", {SYSTEM_STACK}',
        "body": f'"Bricolage Grotesque", {SYSTEM_STACK}',
        "weight": "700",
        "tracking": "-0.04em",
        "webfont": True,
        "css": "css/themes/fonts-bricolage.css",
        "preload": "fonts/bricolage-grotesque-variable-latin.woff2",
    },
    "system": {
        "label": gettext_lazy("Moderne"),
        "head": SYSTEM_STACK,
        "body": SYSTEM_STACK,
        "weight": "800",
        "tracking": "-0.015em",
    },
    "serif": {
        "label": gettext_lazy("Élégante (serif)"),
        "head": '"Iowan Old Style", "Palatino Linotype", Palatino, "Book Antiqua", Georgia, "Noto Serif", serif',
        "body": SYSTEM_STACK,
        "weight": "600",
        "tracking": "-0.01em",
    },
    "humanist": {
        "label": gettext_lazy("Douce (humaniste)"),
        "head": 'Seravek, "Gill Sans Nova", Ubuntu, Calibri, "DejaVu Sans", source-sans-pro, sans-serif',
        "body": 'Seravek, "Gill Sans Nova", Ubuntu, Calibri, "DejaVu Sans", source-sans-pro, sans-serif',
        "weight": "700",
        "tracking": "0",
    },
    "geometric": {
        "label": gettext_lazy("Géométrique"),
        "head": 'Avenir, Montserrat, Corbel, "URW Gothic", source-sans-pro, sans-serif',
        "body": SYSTEM_STACK,
        "weight": "700",
        "tracking": "-0.01em",
    },
    "mono": {
        "label": gettext_lazy("Technique (mono)"),
        "head": 'ui-monospace, "Cascadia Code", "Source Code Pro", Menlo, Consolas, "DejaVu Sans Mono", monospace',
        "body": SYSTEM_STACK,
        "weight": "700",
        "tracking": "-0.02em",
    },
    "rounded": {
        "label": gettext_lazy("Arrondie"),
        "head": 'ui-rounded, "Hiragino Maru Gothic ProN", Quicksand, Comfortaa, Manjari, "Arial Rounded MT", '
        '"Arial Rounded MT Bold", Calibri, source-sans-pro, sans-serif',
        "body": SYSTEM_STACK,
        "weight": "800",
        "tracking": "0",
    },
}
CORNERS = {
    "rounded": {"label": gettext_lazy("Arrondis"), "lg": "28px", "md": "18px", "sm": "12px"},
    "soft": {"label": gettext_lazy("Légers"), "lg": "14px", "md": "10px", "sm": "6px"},
    "sharp": {"label": gettext_lazy("Droits"), "lg": "2px", "md": "2px", "sm": "0"},
}
# Portrait slot per layout: (display width px, largest variant, `sizes`). The srcset never downloads
# more than the slot needs; Signature keeps a 160 px portrait (a sticker in its composition).
PHOTO_DISPLAY = {
    "cover_color": (160, 400, "160px"),
    "card": (136, 400, "(min-width: 48rem) 8.5rem, 4.75rem"),  # card.css: 4.75rem on phones, ≤ 8.5rem
    "split_photo": (520, 800, "(min-width: 64rem) 40vw, 100vw"),
    "editorial": (420, 800, "(min-width: 64rem) 26rem, 80vw"),
    "magazine": (560, 800, "(min-width: 64rem) 36rem, 100vw"),
    "centered": (360, 800, "(min-width: 64rem) 24rem, 90vw"),
    "canvas": (440, 800, "(min-width: 64rem) 28rem, 90vw"),
    "swiss": (460, 800, "(min-width: 64rem) 30rem, 92vw"),
}
LAYOUTS = tuple(Theme.Layout.values)
CTA_MAX = 40


# --- colours & contrast (WCAG 2.x) ------------------------------------------------------------

AA = 4.5
WHITE, INK = "#FFFFFF", "#111111"


def is_hex(value) -> bool:
    if not isinstance(value, str) or len(value) != 7 or value[0] != "#":
        return False
    try:
        int(value[1:], 16)
    except ValueError:
        return False
    return True


def _rgb(value: str) -> tuple[int, int, int]:
    return int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16)


def _hex(rgb) -> str:
    return "#{:02X}{:02X}{:02X}".format(*(max(0, min(255, round(c))) for c in rgb))


def luminance(value: str) -> float:
    def channel(c: int) -> float:
        c = c / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(c) for c in _rgb(value))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def mix(a: str, b: str, t: float) -> str:
    """t = 0 → a, t = 1 → b."""
    ra, rb = _rgb(a), _rgb(b)
    return _hex(tuple(x + (y - x) * t for x, y in zip(ra, rb, strict=True)))


def readable_on(background: str) -> str:
    """White or near-black, whichever reads best on `background` (one of them always passes AA)."""
    for candidate in sorted((WHITE, INK), key=lambda c: -contrast(c, background)):
        if contrast(candidate, background) >= AA:
            return candidate
    return "#000000" if contrast("#000000", background) >= contrast(WHITE, background) else WHITE


def ensure_contrast(color: str, backgrounds: list[str], target: float = AA) -> str:
    """`color` darkened (light backgrounds) or lightened (dark ones) until it passes on every background."""

    def worst(c: str) -> float:
        return min(contrast(c, bg) for bg in backgrounds)

    if worst(color) >= target:
        return color
    dark_bg = sum(luminance(bg) for bg in backgrounds) / len(backgrounds) < 0.18
    towards = "#FFFFFF" if dark_bg else "#000000"
    for step in range(1, 21):
        candidate = mix(color, towards, step / 20)
        if worst(candidate) >= target:
            return candidate
    return readable_on(backgrounds[0])


def clean_palette(value, base: dict | None = None) -> dict:
    """A complete, valid palette: invalid or missing keys fall back to `base`, then to Signature."""
    base = base or SIGNATURE_PALETTE
    value = value if isinstance(value, dict) else {}
    out = {}
    for key in PALETTE_KEYS:
        candidate = value.get(key)
        fallback = base.get(key) if is_hex(base.get(key)) else SIGNATURE_PALETTE[key]
        out[key] = candidate.upper() if is_hex(candidate) else fallback.upper()
    return out


def derive_tokens(palette: dict) -> dict:
    """CSS custom properties of a page, every text colour checked for AA on its background."""
    p = clean_palette(palette)
    bg, surface = p["background"], p["surface"]
    dark = luminance(bg) < 0.18
    text = ensure_contrast(p["text"], [bg, surface])
    primary = p["primary"]
    accent = p["accent"]
    soft = mix(surface, primary, 0.14 if dark else 0.08)
    # muted text also sits on soft tints (opening-hours card status): AA on all three
    muted = ensure_contrast(mix(text, surface, 0.35), [bg, surface, soft])
    return {
        "primary": primary,
        "on-primary": readable_on(primary),
        "primary-ink": ensure_contrast(primary, [bg, surface]),  # primary used as text/links
        "accent": accent,
        "on-accent": readable_on(accent),
        "accent-ink": ensure_contrast(accent, [bg, surface], 3.0),  # large/decorative text only
        "accent-text": ensure_contrast(accent, [bg, surface]),  # accent as small text (kickers, indexes): AA
        "bg": bg,
        "surface": surface,
        "text": text,
        "muted": muted,
        "line": mix(surface, text, 0.16 if dark else 0.12),
        "soft": soft,
        "on-soft": ensure_contrast(text, [soft]),
        # decorative only (shapes, gradients, glows): never behind text
        "primary-deep": mix(primary, "#000000", 0.34),
        "accent-soft": mix(bg, accent, 0.24),
        "scheme": "dark" if dark else "light",
    }


# --- resolution -----------------------------------------------------------------------------


def _fallback_theme() -> Theme:
    """Unsaved Signature theme: pages keep rendering even if the catalogue is empty."""
    return Theme(
        code=DEFAULT_THEME_CODE,
        name="Modulis Signature",
        category=Theme.Category.UNIVERSEL,
        layout=Theme.Layout.COVER_COLOR,
        palette=dict(SIGNATURE_PALETTE),
        font_pair="archivo",
        corners="rounded",
        sections=list(SECTION_KEYS),
        cta_label="",
    )


def default_theme() -> Theme:
    try:
        with transaction.atomic():
            theme = Theme.objects.filter(code=DEFAULT_THEME_CODE).first()
    except DatabaseError:  # table missing (tests without migrations, broken deploy): never break pages
        theme = None
    return theme or _fallback_theme()


def get_theme(code: str) -> Theme | None:
    if not code:
        return None
    return Theme.objects.filter(code=code).first()


def settings_for(profile: Profile) -> ProfileTheme | None:
    try:
        with transaction.atomic():
            return ProfileTheme.objects.select_related("theme").filter(profile=profile).first()
    except DatabaseError:
        logger.warning("ProfileTheme lookup failed for profile %s", profile.pk)
        return None


@dataclass
class ResolvedTheme:
    theme: Theme
    layout: str
    palette: dict
    font_pair: str
    corners: str
    sections: list[dict]
    cta_label: str
    style_options: dict = field(default_factory=lambda: dict(STYLE_DEFAULTS))
    version_seed: str = ""
    tokens: dict = field(default_factory=dict)

    def __post_init__(self):
        self.style_options = clean_style_options(self.style_options)
        self.tokens = derive_tokens(self.palette)

    @property
    def font(self) -> dict:
        return FONT_PAIRS[self.font_pair]

    @property
    def template(self) -> str:
        return f"public/themes/{self.layout}.html"

    @property
    def uses_webfont(self) -> bool:
        return bool(self.font.get("webfont"))

    @property
    def font_css(self) -> str:
        """Static path of the @font-face stylesheet ("" for system fonts)."""
        return self.font.get("css", "") if self.uses_webfont else ""

    @property
    def font_preload(self) -> str:
        """Static path of the display face to preload ("" for system fonts)."""
        return self.font.get("preload", "") if self.uses_webfont else ""

    def css(self) -> str:
        t, font, radius = self.tokens, self.font, CORNERS[self.corners]
        props = [
            *(f"--c-{name}:{t[name]}" for name in t if name != "scheme"),
            f"--r-lg:{radius['lg']}",
            f"--r-md:{radius['md']}",
            f"--r-sm:{radius['sm']}",
            f"--f-head:{font['head']}",
            f"--f-body:{font['body']}",
            f"--f-head-weight:{font['weight']}",
            f"--f-head-tracking:{font['tracking']}",
            f"--f-head-vary:{font.get('vary', 'normal')}",
            f"color-scheme:{t['scheme']}",
        ]
        return "/* Modulis — theme " + self.theme.code + " */\n:root{" + ";".join(props) + "}\n"

    @property
    def body_classes(self) -> str:
        opts = self.style_options
        return (
            f"t-dens--{opts['density']} t-srv--{opts['service_card']} t-gal--{opts['gallery_grid']} "
            f"t-bg--{opts['bg_pattern']} t-btn--{opts['button_style']} "
            f"t-frame--{opts['photo_frame']} t-hero--{opts['hero_accent']}"
        )

    @property
    def version(self) -> str:
        payload = f"{self.css()}|{self.layout}|{self.body_classes}|{self.version_seed}"
        return hashlib.sha256(payload.encode()).hexdigest()[:12]

    def visible_sections(self) -> list[str]:
        return [s["key"] for s in self.sections if s["visible"]]


def _resolved(theme: Theme, data: dict, *, version_seed: str = "", profile: Profile | None = None) -> ResolvedTheme:
    data = data or {}
    font = data.get("font_pair") or theme.font_pair
    corners = data.get("corners") or theme.corners
    layout = data.get("hero_variant") or theme.layout
    return ResolvedTheme(
        theme=theme,
        layout=layout if layout in LAYOUTS else Theme.Layout.COVER_COLOR,
        palette=clean_palette(data.get("palette") or {}, base=clean_palette(theme.palette)),
        font_pair=font if font in FONT_PAIRS else "system",
        corners=corners if corners in CORNERS else "rounded",
        sections=normalize_sections(data.get("sections") or theme.sections),
        cta_label=effective_cta(theme, data.get("cta_label") or "", profile)[:CTA_MAX],
        style_options=clean_style_options(data.get("style_options")),
        version_seed=version_seed,
    )


def theme_defaults(theme: Theme, profile: Profile | None = None) -> dict:
    return {
        "theme": theme.code,
        "palette": clean_palette(theme.palette),
        "font_pair": theme.font_pair if theme.font_pair in FONT_PAIRS else "system",
        "corners": theme.corners if theme.corners in CORNERS else "rounded",
        "hero_variant": theme.layout,
        # "" = "the default button", resolved at display time by effective_cta (follows the trade):
        # a pro who never touches the field never stores a label that would freeze it
        "cta_label": "",
        "sections": normalize_sections(
            theme.sections,
            block_keys=block_keys_for(profile) if profile is not None else None,
        ),
        "style_options": dict(STYLE_DEFAULTS),
    }


def live_data(pt: ProfileTheme) -> dict:
    return {
        "theme": pt.theme.code,
        "palette": pt.palette,
        "font_pair": pt.font_pair,
        "corners": pt.corners,
        "hero_variant": pt.hero_variant,
        "cta_label": pt.cta_label,
        "sections": pt.sections,
        "style_options": clean_style_options(pt.style_options),
    }


def block_keys_for(profile: Profile) -> list[str]:
    """Section keys of the page's blocks the public may see (moderated blocks excluded)."""
    from apps.blocks.models import PageBlock

    if profile.pk is None:
        return []
    pks = PageBlock.objects.filter(profile=profile, moderated=False).order_by("pk").values_list("pk", flat=True)
    return [f"b{pk}" for pk in pks]


def resolve(profile: Profile, source="live") -> ResolvedTheme:
    """Settings a page renders with, the page's blocks placed in its sections (apps.blocks)."""
    resolved = _resolve_settings(profile, source)
    resolved.sections = normalize_sections(resolved.sections, block_keys=block_keys_for(profile))
    return resolved


def _resolve_settings(profile: Profile, source="live") -> ResolvedTheme:
    """Settings a page renders with: the live ones, the draft (preview) or a theme's defaults."""
    if isinstance(source, Theme):
        return _resolved(source, theme_defaults(source, profile), version_seed="preview", profile=profile)
    pt = settings_for(profile)
    if pt is None:
        theme = default_theme()
        data = theme_defaults(theme, profile)
        if theme.code == DEFAULT_THEME_CODE and is_hex(profile.cover_color):
            data["palette"] = {**data["palette"], "primary": profile.cover_color}  # colour chosen at onboarding
        return _resolved(theme, data, profile=profile)
    if source == "draft" and pt.draft:
        theme = get_theme(pt.draft.get("theme")) or pt.theme
        return _resolved(theme, pt.draft, version_seed="draft", profile=profile)
    return _resolved(pt.theme, live_data(pt), version_seed=str(pt.published_version), profile=profile)


# --- entitlements & gallery -----------------------------------------------------------------


def has_premium(profile: Profile) -> bool:
    try:
        from apps.billing.services import has
    except ImportError:  # pragma: no cover - billing is always installed
        return False
    try:
        with transaction.atomic():
            return bool(has(profile, PREMIUM_ENTITLEMENT))
    except (DatabaseError, LookupError) as exc:
        logger.warning("premium_themes lookup failed for profile %s: %s", profile.pk, exc.__class__.__name__)
        return False


def can_use(profile: Profile, theme: Theme, *, premium: bool | None = None) -> bool:
    if not theme.is_active:
        return False
    if not theme.is_premium:
        return True
    return has_premium(profile) if premium is None else premium


def gallery_themes(category: str | None = None):
    qs = Theme.objects.filter(is_active=True).order_by("order", "name")
    if category:
        qs = qs.filter(category=category)
    return qs


class ThemeError(Exception):
    """A business rule refused the action (message is user-facing)."""


def delete_user_templates(user) -> int:
    """Right to erasure: a template's manifest can hold the pro's name and block texts, and a shared
    code would keep spreading them after the account is gone. Called when the account is anonymized."""
    deleted, _per_model = UserTemplate.objects.filter(owner=user).delete()
    return deleted


def themes_enabled() -> bool:
    from apps.platform.services import feature

    return feature("themes")


def _get_or_create_settings(profile: Profile) -> ProfileTheme:
    pt = ProfileTheme.objects.select_for_update().select_related("theme").filter(profile=profile).first()
    if pt is not None:
        return pt
    theme = default_theme()
    if theme.pk is None:
        raise ThemeError(_("Les modèles ne sont pas encore installés."))
    data = theme_defaults(theme, profile)
    if is_hex(profile.cover_color):
        data["palette"]["primary"] = profile.cover_color.upper()
    return ProfileTheme.objects.create(
        profile=profile,
        theme=theme,
        palette=data["palette"],
        font_pair=data["font_pair"],
        corners=data["corners"],
        hero_variant=data["hero_variant"],
        cta_label=data["cta_label"],
        sections=data["sections"],
        style_options=data["style_options"],
    )


def _check_usable(profile: Profile, theme: Theme) -> None:
    if not theme.is_active:
        raise ThemeError(_("Ce modèle n'est plus disponible."))
    if theme.is_premium and not has_premium(profile):
        raise ThemeError(_("Ce modèle est réservé aux offres Essentiel et Pro."))


@transaction.atomic
def assign_theme(profile: Profile, theme: Theme) -> ProfileTheme:
    """Make `theme` (with its defaults) the live theme of `profile`, no entitlement check.

    For trusted callers only (demo data, support): pros go through start_with_theme + publish.
    """
    data = theme_defaults(theme, profile)
    pt = ProfileTheme.objects.select_for_update().filter(profile=profile).first() or ProfileTheme(profile=profile)
    pt.theme = theme
    pt.palette = data["palette"]
    pt.font_pair = data["font_pair"]
    pt.corners = data["corners"]
    pt.hero_variant = data["hero_variant"]
    pt.cta_label = data["cta_label"]
    pt.sections = data["sections"]
    pt.style_options = data["style_options"]
    pt.draft = {}
    pt.published_at = timezone.now()
    pt.published_version += 1
    pt.save()
    return pt


@transaction.atomic
def sync_cover_color(profile: Profile) -> None:
    """Mirror `profile.cover_color` onto ProfileTheme when no custom theme has been published yet."""
    if not is_hex(profile.cover_color):
        return
    pt = ProfileTheme.objects.select_for_update().select_related("theme").filter(profile=profile).first()
    if pt is None or pt.published_version > 0 or pt.theme.code != DEFAULT_THEME_CODE:
        return
    color = profile.cover_color.upper()
    pt.palette = {**clean_palette(pt.palette, base=clean_palette(pt.theme.palette)), "primary": color}
    update_fields = ["palette", "updated_at"]
    if pt.draft and pt.draft.get("theme") == DEFAULT_THEME_CODE:
        draft_palette = clean_palette(pt.draft.get("palette"), base=clean_palette(pt.theme.palette))
        pt.draft = {**pt.draft, "palette": {**draft_palette, "primary": color}}
        update_fields.append("draft")
    pt.save(update_fields=update_fields)


@transaction.atomic
def start_with_theme(profile: Profile, theme: Theme, *, reset_structure: bool = False) -> ProfileTheme:
    """“Utiliser ce modèle”: switch draft visuals to `theme` while preserving section/block structure."""
    if not themes_enabled():
        raise ThemeError(_("Le choix des modèles est momentanément indisponible."))
    had_settings = ProfileTheme.objects.filter(profile=profile).exists()
    pt = _get_or_create_settings(profile)
    if theme.pk == pt.theme_id:  # back to the live theme: start from its live customisations (unless reset)
        pt.draft = (
            theme_defaults(theme, profile)
            if reset_structure
            else {**live_data(pt), "palette": clean_palette(pt.palette, base=clean_palette(theme.palette))}
        )
    else:
        _check_usable(profile, theme)
        new_draft = theme_defaults(theme, profile)
        if had_settings and not reset_structure:
            previous = pt.draft if (pt.draft and get_theme(pt.draft.get("theme"))) else live_data(pt)
            prev_theme = get_theme(previous.get("theme")) or pt.theme
            # Keep the pro's custom section order/visibility (and custom PageBlock placements).
            if previous.get("sections"):
                new_draft["sections"] = normalize_sections(previous["sections"], block_keys=block_keys_for(profile))
            # Keep a custom button label written intentionally by the pro.
            prev_cta = (previous.get("cta_label") or "").strip()
            if prev_cta and prev_cta != default_cta(prev_theme, profile):
                new_draft["cta_label"] = prev_cta[:CTA_MAX]
        pt.draft = new_draft
    pt.draft_updated_at = timezone.now()
    pt.save(update_fields=["draft", "draft_updated_at", "updated_at"])
    return pt


def current_draft(profile: Profile) -> dict:
    """The draft to edit: the saved draft, else a copy of the live settings."""
    pt = settings_for(profile)
    if pt is None:
        theme = default_theme()
        data = theme_defaults(theme, profile)
        if is_hex(profile.cover_color):
            data["palette"]["primary"] = profile.cover_color.upper()
        return data
    if pt.draft and get_theme(pt.draft.get("theme")):
        return pt.draft
    return {**live_data(pt), "palette": clean_palette(pt.palette, base=clean_palette(pt.theme.palette))}


def clean_draft(theme: Theme, data: dict) -> dict:
    """Validate customisations; raises ValidationError with a plain-language message."""
    palette = data.get("palette") or {}
    if not isinstance(palette, dict) or any(not is_hex(palette.get(k)) for k in PALETTE_KEYS):
        raise ValidationError(_("Choisis des couleurs valides (format #RRGGBB)."))
    font = data.get("font_pair")
    if font not in FONT_PAIRS:
        raise ValidationError(_("Choisis une typographie de la liste."))
    corners = data.get("corners")
    if corners not in CORNERS:
        raise ValidationError(_("Choisis un style d'angles de la liste."))
    hero = data.get("hero_variant")
    if hero not in LAYOUTS:
        raise ValidationError(_("Choisis un en-tête de la liste."))
    cta = " ".join(str(data.get("cta_label") or "").split())
    if len(cta) > CTA_MAX:
        raise ValidationError(_("Le texte du bouton doit faire %(n)d caractères au plus.") % {"n": CTA_MAX})
    return {
        "theme": theme.code,
        "palette": clean_palette(palette),
        "font_pair": font,
        "corners": corners,
        "hero_variant": hero,
        "cta_label": cta,
        "sections": normalize_sections(data.get("sections")),
        "style_options": clean_style_options(data.get("style_options")),
    }


@transaction.atomic
def save_draft_for_theme(profile: Profile, theme: Theme, data: dict) -> ProfileTheme:
    """Validate `data` against `theme` and save it as the profile's current draft."""
    if not themes_enabled():
        raise ThemeError(_("Le choix des modèles est momentanément indisponible."))
    pt = _get_or_create_settings(profile)
    clean = _clean_draft_for(profile, theme, data)
    pt.draft = clean
    pt.draft_updated_at = timezone.now()
    pt.save(update_fields=["draft", "draft_updated_at", "updated_at"])
    return pt


def _clean_draft_for(profile: Profile, theme: Theme, data: dict) -> dict:
    """clean_draft + the page's own blocks: foreign or deleted block keys dropped, missing ones kept."""
    clean = _store_default_cta_as_empty(theme, clean_draft(theme, data), profile)
    clean["sections"] = normalize_sections(clean["sections"], block_keys=block_keys_for(profile))
    return clean


def _store_default_cta_as_empty(theme: Theme, clean: dict, profile: Profile) -> dict:
    """The editor shows the default button pre-filled: saving it untouched must keep it a default."""
    if clean.get("cta_label") == default_cta(theme, profile):  # a label typed on purpose is kept as is
        clean["cta_label"] = ""
    return clean


@transaction.atomic
def save_draft(profile: Profile, data: dict) -> ProfileTheme:
    if not themes_enabled():
        raise ThemeError(_("Le choix des modèles est momentanément indisponible."))
    pt = _get_or_create_settings(profile)
    theme = get_theme((pt.draft or {}).get("theme")) or pt.theme
    clean = _clean_draft_for(profile, theme, data)
    pt.draft = clean
    pt.draft_updated_at = timezone.now()
    pt.save(update_fields=["draft", "draft_updated_at", "updated_at"])
    return pt


# --- publication ----------------------------------------------------------------------------


@dataclass
class PublishResult:
    profile: Profile
    version: int
    indexable: bool
    blockers: list[str]
    instant: bool  # search engines notified right now (flush_now enqueued)


def seo_readiness(profile: Profile) -> dict:
    from apps.profiles.services import completeness_items, compute_completeness, indexability_blockers

    profile.completeness_score = compute_completeness(profile)
    blockers = indexability_blockers(profile)
    return {
        "score": profile.completeness_score,
        "items": completeness_items(profile),
        "blockers": blockers,
        "indexable": not blockers,
        "public": profile.is_publicly_visible,
    }


def _instant_publish_enabled() -> bool:
    from apps.platform.services import feature

    return feature("instant_publish") and feature("indexing")


def publish(profile: Profile) -> PublishResult:
    """“Valider et publier”: draft → live, new stylesheet version, content date bumped, engines notified.

    Runs inside the caller's transaction (ATOMIC_REQUESTS); the indexing work happens on commit.
    """
    from apps.profiles.services import refresh_seo_state
    from apps.seo.indexing import queue_urls, related_urls

    if not themes_enabled():
        raise ThemeError(_("Le choix des modèles est momentanément indisponible."))
    with transaction.atomic():
        pt = _get_or_create_settings(profile)
        theme = get_theme((pt.draft or {}).get("theme")) or pt.theme
        _check_usable(profile, theme)
        data = clean_draft(theme, pt.draft or live_data(pt))
        pt.theme = theme
        pt.palette = data["palette"]
        pt.font_pair = data["font_pair"]
        pt.corners = data["corners"]
        pt.hero_variant = data["hero_variant"]
        pt.cta_label = data["cta_label"]
        pt.sections = data["sections"]
        pt.style_options = data["style_options"]
        pt.draft = {}
        pt.published_at = timezone.now()
        pt.published_version += 1
        pt.save()

    # The page HTML changed: new content date (sitemap lastmod) and indexing state recomputed.
    profile = refresh_seo_state(profile, content_changed=True)
    indexable = profile.is_indexable
    instant = False
    if indexable:
        urls = [profile.absolute_url, *related_urls(profile)]
        transaction.on_commit(lambda: queue_urls(urls))
        # At most one immediate flush per page every FLUSH_NOW_COOLDOWN: beyond that, the periodic
        # queue flush sends the URLs (no way to hammer the search-engine APIs by re-publishing).
        if _instant_publish_enabled() and cache.add(FLUSH_NOW_LOCK.format(pk=profile.pk), 1, FLUSH_NOW_COOLDOWN):
            instant = True
            transaction.on_commit(_flush_now)
    from apps.profiles.services import indexability_blockers

    return PublishResult(
        profile=profile,
        version=pt.published_version,
        indexable=indexable,
        blockers=[] if indexable else indexability_blockers(profile),
        instant=instant,
    )


FLUSH_NOW_LOCK = "themes:flush-now:{pk}"
FLUSH_NOW_COOLDOWN = 10 * 60  # seconds


def _flush_now() -> None:
    from apps.seo.tasks import flush_now

    try:
        flush_now()
    except Exception:  # the periodic flush will catch up: publication never fails because of a queue
        logger.exception("flush_now could not be enqueued")


def notification_status(profile: Profile, since=None) -> dict:
    """What happened to the search-engine notification of this page since `since` (publication)."""
    from apps.platform.services import feature
    from apps.seo.models import IndexingLog, IndexingQueue

    url = profile.absolute_url
    if not profile.is_indexable:
        return {"state": "not_indexable", "final": True}
    if not (feature("indexing") and settings.KLIZ_ENABLED):
        return {"state": "disabled", "final": True}
    logs = IndexingLog.objects.order_by("-created_at")
    if since is not None:
        logs = logs.filter(created_at__gte=since)
    for log in logs[:50]:
        if url in (log.urls or []) or log.sample_url == url:
            return {
                "state": "sent" if log.success else "retry",
                "provider": log.provider,
                "at": log.created_at,
                "final": True,
            }
    if IndexingQueue.objects.filter(url=url).exists():
        return {"state": "queued", "final": False}
    stale = since is not None and timezone.now() - since > STATUS_POLL_WINDOW
    return {"state": "pending", "final": stale}


STATUS_POLL_WINDOW = timedelta(minutes=2)


# --- page outline (page builder, apps.blocks) -------------------------------------------------
# The outline is edited live (like the rest of the page content) and mirrored into the draft of the
# customizer when there is one, so publishing a draft never brings back an old order.


@transaction.atomic
def _edit_sections(profile: Profile, mutate) -> list[dict]:
    from apps.blocks.models import PageBlock

    pt = _get_or_create_settings(profile)
    keys = [f"b{pk}" for pk in PageBlock.objects.filter(profile=profile).order_by("pk").values_list("pk", flat=True)]
    pt.sections = mutate(normalize_sections(pt.sections, block_keys=keys))
    fields = ["sections", "updated_at"]
    if pt.draft:
        pt.draft = {**pt.draft, "sections": mutate(normalize_sections(pt.draft.get("sections"), block_keys=keys))}
        fields.append("draft")
    pt.save(update_fields=fields)
    return pt.sections


def insert_block_section(profile: Profile, key: str) -> None:
    """A new block appears just before Contact (normalize_sections inserts the missing keys there)."""
    _edit_sections(profile, lambda sections: sections)


def remove_block_section(profile: Profile, key: str) -> None:
    _edit_sections(profile, lambda sections: [s for s in sections if s["key"] != key])


def page_outline(profile: Profile) -> list[dict]:
    """Live order of the page (sections and blocks), for the page builder."""
    from apps.blocks.models import PageBlock

    pt = settings_for(profile)
    keys = [f"b{pk}" for pk in PageBlock.objects.filter(profile=profile).order_by("pk").values_list("pk", flat=True)]
    raw = pt.sections if pt is not None else default_theme().sections
    return normalize_sections(raw, block_keys=keys)


def move_section(profile: Profile, key: str, direction: str) -> None:
    """Swap with the neighbour above/below. Contact stays last: nothing moves below it."""

    def mutate(sections):
        index = next((i for i, s in enumerate(sections) if s["key"] == key), None)
        if index is None or key == "contact":
            return sections
        target = index - 1 if direction == "up" else index + 1
        if not 0 <= target < len(sections) or sections[target]["key"] == "contact":
            return sections
        sections[index], sections[target] = sections[target], sections[index]
        return sections

    _edit_sections(profile, mutate)


def set_section_visible(profile: Profile, key: str, visible: bool) -> None:
    def mutate(sections):
        for s in sections:
            if s["key"] == key:
                s["visible"] = bool(visible) or key in LOCKED_SECTIONS
        return sections

    _edit_sections(profile, mutate)
