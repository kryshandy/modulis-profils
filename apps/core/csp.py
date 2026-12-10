"""Per-response Content-Security-Policy additions (django-csp 4).

The global policy (settings.CONTENT_SECURITY_POLICY) only allows our own origin. Third-party hosts
are added on the few responses that need them, never site-wide:
- Cloudflare Turnstile: pages showing the anti-bot widget;
- Firebase Phone Auth + its invisible reCAPTCHA (ADR-0009): the code screens of the Firebase channel.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from django.conf import settings

TURNSTILE = {
    "script-src": ["https://challenges.cloudflare.com"],
    "frame-src": ["https://challenges.cloudflare.com"],
}

# Path-scoped sources: whole www.gstatic.com / www.google.com hosts also serve JSONP endpoints and
# reusable libraries (known CSP bypasses), so only the Firebase SDK and reCAPTCHA paths are allowed.
FIREBASE = {
    "script-src": [
        "https://www.gstatic.com/firebasejs/",  # SDK (static/js/firebase-otp.js)
        "https://www.gstatic.com/recaptcha/",
        "https://www.google.com/recaptcha/",
        "https://apis.google.com/js/",
    ],
    "connect-src": [
        "https://identitytoolkit.googleapis.com",
        "https://securetoken.googleapis.com",
        "https://www.googleapis.com",
    ],
    "frame-src": ["https://www.google.com/recaptcha/", "https://recaptcha.google.com/recaptcha/"],
}


def _firebase_auth_origin() -> str:
    """Origin for settings.FIREBASE_WEB_AUTH_DOMAIN, or '' when unset/invalid."""
    raw = (getattr(settings, "FIREBASE_WEB_AUTH_DOMAIN", "") or "").strip()
    if not raw or any(ch.isspace() for ch in raw):
        return ""
    candidate = raw if "://" in raw else f"https://{raw}"
    try:
        parts = urlsplit(candidate)
        hostname = parts.hostname
    except ValueError:  # e.g. "[bad" — a misconfiguration must not turn the code screen into a 500
        return ""
    if parts.scheme != "https" or not parts.netloc or not hostname:
        return ""
    return f"https://{parts.netloc}"


def firebase_policy() -> dict[str, list[str]]:
    """Build Firebase CSP additions scoped to the configured authDomain (no wildcard *.firebaseapp.com)."""
    policy = {directive: list(sources) for directive, sources in FIREBASE.items()}
    origin = _firebase_auth_origin()
    if origin:
        policy["connect-src"].append(origin)
        policy["frame-src"].append(origin)
    return policy


def allow(response, *policies: dict):
    """Add the sources of `policies` to this response's CSP (merged with any earlier addition)."""
    update = {key: list(values) for key, values in (getattr(response, "_csp_update", None) or {}).items()}
    for policy in policies:
        resolved = firebase_policy() if policy is FIREBASE else policy
        for directive, sources in resolved.items():
            current = update.setdefault(directive, [])
            current.extend(s for s in sources if s not in current)
    response._csp_update = update
    return response
