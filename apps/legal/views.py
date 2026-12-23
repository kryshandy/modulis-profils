"""CGU, privacy policy, legal notice, and the acceptance screen of the pro space."""

from __future__ import annotations

from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.accounts.reauth import is_recently_verified, redirect_to_reauth
from apps.seo.meta import page_meta

from .conf import LEGAL_CHANGES, LEGAL_EFFECTIVE_DATE, LEGAL_VERSION, company
from .services import needs_acceptance, record_acceptance, refuse_terms_and_delete_account


def _context(**extra) -> dict:
    return {"legal": company(), "legal_version": LEGAL_VERSION, "legal_date": LEGAL_EFFECTIVE_DATE, **extra}


def _document(request, template: str, doc: str, name: str, description: str):
    """Public legal page: indexable, with the full head meta (description, canonical, Open Graph)."""
    meta = page_meta(title=f"{name} – {settings.SITE_NAME}", description=description, path=request.path, indexable=True)
    return render(request, template, _context(doc=doc, meta=meta))


@require_GET
def terms(request):
    return _document(
        request,
        "legal/cgu.html",
        "terms",
        "Conditions générales d'utilisation",
        f"Conditions d'utilisation de {settings.SITE_NAME} : pages pros gratuites, cartes NFC, offres payantes, "
        "contenus publiés, modération, responsabilités et résiliation.",
    )


@require_GET
def privacy(request):
    return _document(
        request,
        "legal/confidentialite.html",
        "privacy",
        "Politique de confidentialité",
        f"Comment {settings.SITE_NAME} collecte, utilise, protège et conserve vos données personnelles "
        "(téléphone, page pro, statistiques), et comment exercer vos droits.",
    )


@require_GET
def notice(request):
    return _document(
        request,
        "legal/mentions_legales.html",
        "notice",
        "Mentions légales",
        f"Mentions légales de {settings.SITE_NAME} : éditeur, directeur de la publication, hébergeur, contact "
        "et propriété intellectuelle du site et des pages pros.",
    )


def _safe_next(request, value: str) -> str:
    if value and url_has_allowed_host_and_scheme(value, allowed_hosts={request.get_host()}, require_https=False):
        return value
    return "/espace/"


def _render_accept(request, *, nxt: str, error: bool = False, delete_error: bool = False, delete_open: bool = False):
    first_time = not request.user.terms_version
    context = _context(
        next=nxt,
        changes=LEGAL_CHANGES,
        first_time=first_time,
        error=error,
        delete_error=delete_error,
        delete_open=delete_open,
    )
    return render(request, "legal/accept.html", context, status=400 if (error or delete_error) else 200)


@login_required(login_url="dashboard:login")
@require_http_methods(["GET", "POST"])
def accept(request):
    nxt = _safe_next(request, request.POST.get("next") or request.GET.get("next", ""))
    if not needs_acceptance(request.user):
        return redirect(nxt)
    error = False
    if request.method == "POST":
        if request.POST.get("accept") == "1":
            record_acceptance(request.user)
            return redirect(nxt)
        error = True
    return _render_accept(request, nxt=nxt, error=error, delete_open=request.GET.get("suppression") == "1")


@login_required(login_url="dashboard:login")
@require_POST
def refuse_delete(request):
    """Allow an authenticated pro who refuses the CGU to delete/anonymize their account directly."""
    nxt = _safe_next(request, request.POST.get("next", ""))
    if not needs_acceptance(request.user):
        return redirect(nxt)
    if request.POST.get("confirm_delete") != "1":
        return _render_accept(request, nxt=nxt, delete_error=True)
    if not is_recently_verified(request):  # a stolen session alone must not erase the account
        back = reverse("legal:accept") + "?" + urlencode({"next": nxt, "suppression": "1"})
        return redirect_to_reauth(request, back)
    refuse_terms_and_delete_account(request.user)
    logout(request)
    messages.info(request, _("Ton compte et tes pages ont été supprimés."))
    return redirect("dashboard:login")
