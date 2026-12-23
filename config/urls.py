"""Root URL map. ORDER MATTERS: profile slugs live at the root, so they come last.

Every first-level segment declared here must be in profiles.services.SYSTEM_RESERVED_SLUGS
(enforced by apps/core/tests/test_reserved_slugs.py).
"""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.templatetags.static import static as static_url
from django.urls import include, path
from django.utils.cache import patch_cache_control
from django.views.generic import RedirectView

from apps.core.views import healthz
from apps.public.http import mark_language_independent


class FaviconRedirect(RedirectView):
    """Resolved per request: the hashed static name (ManifestStaticFilesStorage) is never read at import."""

    permanent = False  # 302: the target is a hashed static name that changes (301s are for old slugs)

    def get_redirect_url(self, *args, **kwargs):
        return static_url("img/brand/favicon-32.png")

    def get(self, request, *args, **kwargs):
        # Asked on every visit: cacheable for a day, the same for every language.
        response = mark_language_independent(super().get(request, *args, **kwargs))
        patch_cache_control(response, public=True, max_age=86400)
        return response


admin.site.site_header = "Modulis Profils — Administration"
admin.site.site_title = "Modulis Profils"
admin.site.index_title = "Tableau de bord"

urlpatterns = [
    path("healthz", healthz, name="healthz"),
    # Browsers and crawlers ask for /favicon.ico whatever the page declares (admin, raw files…).
    path("favicon.ico", FaviconRedirect.as_view(), name="favicon"),
    path(settings.ADMIN_URL, admin.site.urls),
    path("", include("apps.legal.urls")),  # /cgu, /confidentialite, /mentions-legales, /espace/conditions
    path("espace/modeles/", include("apps.themes.urls")),  # site templates gallery, preview, publish
    path("espace/", include("apps.dashboard.urls")),
    path("c/", include("apps.cards.urls")),
    path("paiements/", include("apps.billing.urls")),
    path("signaler/", include("apps.moderation.urls")),
    path("", include("apps.analytics.urls")),  # /p/… pixel, /a/… click tracking
    path("", include("apps.seo.urls")),  # robots.txt, sitemaps, IndexNow key file
    path("", include("apps.public.urls")),  # home, directory, /<slug> — MUST stay last
]

if settings.DEBUG:
    urlpatterns = static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT) + urlpatterns
