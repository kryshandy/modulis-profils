"""Recent proof of phone possession, required before irreversible actions (page / account erasure,
disabling a card, which is final).

A stolen session cookie alone must not be enough to erase an account: the dashboard asks for a fresh
one-time code (purpose `reauth`) when the last proof of this session is older than
`REAUTH_MAX_AGE_SECONDS`. The proof lives in the session, bound to the user's pk, and is set by a
successful login and by the re-verification screen (apps.dashboard.views.auth.reauth_view).
"""

from __future__ import annotations

import time

from django.conf import settings
from django.contrib import messages
from django.http import HttpRequest, HttpResponseRedirect
from django.shortcuts import redirect
from django.utils.translation import gettext as _

SESSION_VERIFIED = "phone_proof"
SESSION_NEXT = "reauth_next"


def max_age() -> int:
    return int(getattr(settings, "REAUTH_MAX_AGE_SECONDS", 10 * 60))


def mark_verified(request: HttpRequest) -> None:
    """Record that the logged-in user has just proved possession of their phone."""
    request.session[SESSION_VERIFIED] = {"uid": request.user.pk, "at": int(time.time())}


def is_recently_verified(request: HttpRequest) -> bool:
    proof = request.session.get(SESSION_VERIFIED)
    if not isinstance(proof, dict) or not request.user.is_authenticated:
        return False
    if proof.get("uid") != request.user.pk:
        return False
    try:
        age = int(time.time()) - int(proof.get("at", 0))
    except (TypeError, ValueError):
        return False
    return 0 <= age <= max_age()


def redirect_to_reauth(request: HttpRequest, next_url: str, message: str | None = None) -> HttpResponseRedirect:
    """Send the user to the code screen, then back to `next_url` (a server-built path, never user input)."""
    request.session[SESSION_NEXT] = next_url
    default = _("Pour ta sécurité, confirme que c'est bien toi avec un code avant de supprimer.")
    messages.info(request, message or default)
    return redirect("dashboard:reauth")
