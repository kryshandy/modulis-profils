"""Dev/CI helper: validate a `modulis-theme/v1` JSON manifest, WCAG AA contrast, and optionally render check."""

from __future__ import annotations

import re
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.test import RequestFactory

from apps.themes import manifest, services

INLINE_SCRIPT_RE = re.compile(r"<script(?![^>]*\bsrc=)(?![^>]*application/ld\+json)[^>]*>", re.I)


class Command(BaseCommand):
    help = "Valide un fichier manifeste de modèle personnalisé (modulis-theme/v1) et son contraste WCAG AA."

    def add_arguments(self, parser):
        parser.add_argument("path", help="Chemin vers le fichier .json du modèle")
        parser.add_argument(
            "--render-slug",
            default="",
            help="Slug d'un profil existant (dev) pour vérifier le rendu HTML/CSS sans modifier la base",
        )

    def handle(self, *args, **options):
        file_path = Path(options["path"])
        if not file_path.is_file():
            raise CommandError(f"Fichier introuvable : {file_path}")
        raw = file_path.read_bytes()
        try:
            clean = manifest.validate_manifest(raw)
        except ValidationError as exc:
            raise CommandError(f"Manifeste invalide : {'; '.join(exc.messages)}") from exc

        tokens = services.derive_tokens(clean["palette"])
        self.stdout.write(self.style.SUCCESS(f"OK : {clean['name']} ({clean['schema']})"))
        self.stdout.write(
            f"  layout={clean['layout']} font={clean['font_pair']} corners={clean['corners']} "
            f"blocs={len(clean['starter_blocks'])}"
        )
        self.stdout.write(
            f"  contraste AA : text/bg={services.contrast(tokens['text'], tokens['bg']):.2f} "
            f"primary-ink/bg={services.contrast(tokens['primary-ink'], tokens['bg']):.2f} "
            f"on-primary/primary={services.contrast(tokens['on-primary'], tokens['primary']):.2f}"
        )

        slug = (options.get("render_slug") or "").strip()
        if slug:
            from apps.profiles.models import Profile
            from apps.public.views import render_profile_page, theme_css_response

            profile = Profile.objects.filter(slug=slug, status=Profile.Status.ACTIVE).first()
            if profile is None:
                raise CommandError(f"Profil introuvable : {slug}")
            base_theme = manifest._base_theme_for_layout(clean["layout"])
            resolved = services.ResolvedTheme(
                theme=base_theme,
                layout=clean["layout"],
                palette=clean["palette"],
                font_pair=clean["font_pair"],
                corners=clean["corners"],
                sections=clean["sections"],
                cta_label=clean["cta_label"],
                style_options=clean["style_options"],
                version_seed="validate",
            )
            request = RequestFactory().get(f"/{profile.slug}")
            request.user = profile.user
            html_resp = render_profile_page(
                request,
                profile,
                owner_private=False,
                theme=resolved,
                stylesheet_url=f"/{profile.slug}/theme.css?v={resolved.version}",
                preview=True,
            )
            css_resp = theme_css_response(resolved.css())
            html = html_resp.content.decode("utf-8", errors="replace")
            if html_resp.status_code != 200 or css_resp.status_code != 200:
                raise CommandError(f"Échec du rendu aperçu ({html_resp.status_code}/{css_resp.status_code})")
            if " style=" in html or INLINE_SCRIPT_RE.search(html):
                raise CommandError("Violation CSP détectée dans le rendu (style ou script en ligne).")
            if html.count("<h1") != 1:
                raise CommandError(f"Invariant SEO violé : {html.count('<h1')} balises <h1> au lieu de 1.")
            self.stdout.write(
                self.style.SUCCESS(
                    f"  rendu vérifié (lecture seule) : HTML={len(html_resp.content)} o, "
                    f"theme.css={len(css_resp.content)} o"
                )
            )
