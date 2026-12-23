"""Common settings for every environment.

Environment-specific values come from environment variables (see `.env.example`).
"""

from pathlib import Path

import environ
from django.utils.translation import gettext_lazy as _

BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env()
env_file = BASE_DIR / ".env"
if env_file.exists():
    environ.Env.read_env(env_file)

SECRET_KEY = env("DJANGO_SECRET_KEY")
DEBUG = env.bool("DJANGO_DEBUG", default=False)
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])
CSRF_TRUSTED_ORIGINS = env.list("DJANGO_CSRF_TRUSTED_ORIGINS", default=[])

# Absolute public base URL of the platform, without trailing slash. Used for canonical URLs,
# sitemaps, QR codes and printed card URLs (format frozen forever, see ADR-0003).
SITE_URL = env("SITE_URL", default="http://localhost:8000").rstrip("/")
SITE_NAME = env("SITE_NAME", default="Modulis Profils")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.sitemaps",
    "django.contrib.humanize",
    # Third party
    "django_htmx",
    "csp",
    "huey.contrib.djhuey",
    "django_otp",
    "django_otp.plugins.otp_totp",
    "django_otp.plugins.otp_static",
    # Local apps
    "apps.core",
    "apps.platform",
    "apps.accounts",
    "apps.profiles",
    "apps.cards",
    "apps.seo",
    "apps.analytics",
    "apps.moderation",
    "apps.billing",
    "apps.themes",
    "apps.dashboard",
    "apps.security",
    "apps.legal",
    "apps.blocks",
    "apps.public",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # Must sit ABOVE LocaleMiddleware: drops its `Vary: Accept-Language` on public pages (CDN cache).
    "apps.public.middleware.PublicHeadersMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django_otp.middleware.OTPMiddleware",  # request.user.is_verified() (staff 2FA, ADR-0010)
    "apps.core.middleware.AdminLoginThrottleMiddleware",
    "apps.core.middleware.StaffTwoFactorMiddleware",  # after OTPMiddleware: admin locked until 2FA
    "apps.platform.middleware.MaintenanceModeMiddleware",  # after auth: staff bypass
    "apps.legal.middleware.TermsAcceptanceMiddleware",  # pro space locked until current CGU accepted
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "csp.middleware.CSPMiddleware",
    "django_htmx.middleware.HtmxMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "csp.context_processors.nonce",
                "apps.core.context_processors.site",
            ],
        },
    },
]

DATABASES = {
    "default": env.db("DATABASE_URL", default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}"),
}
DATABASES["default"]["ATOMIC_REQUESTS"] = True
DATABASES["default"]["CONN_MAX_AGE"] = env.int("DATABASE_CONN_MAX_AGE", default=60)
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
# Transitional Django 5.x setting: assume https:// for schemeless URLs in forms (silences RemovedInDjango60Warning).
FORMS_URLFIELD_ASSUME_HTTPS = True

AUTH_USER_MODEL = "accounts.User"
AUTHENTICATION_BACKENDS = ["django.contrib.auth.backends.ModelBackend"]
LOGIN_URL = "dashboard:login"
LOGIN_REDIRECT_URL = "dashboard:home"
LOGOUT_REDIRECT_URL = "dashboard:login"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "fr"
LANGUAGES = [("fr", _("Français")), ("en", _("English"))]
LOCALE_PATHS = [BASE_DIR / "locale"]
TIME_ZONE = "Africa/Douala"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
MEDIA_URL = "/media/"
MEDIA_ROOT = Path(env("MEDIA_ROOT", default=str(BASE_DIR / "media")))
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = 6 * 1024 * 1024

CACHES = {
    "default": env.cache("CACHE_URL", default="locmemcache://modulis"),
}

SESSION_COOKIE_AGE = 60 * 60 * 24 * 30  # 30 days: pros stay logged in on their phone.
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"

# Content Security Policy (django-csp 4): no inline script, no eval, our origin only.
# Turnstile and Firebase/Google hosts are added per response by apps.core.csp.allow() on the
# few pages that need them (login, card activation, Firebase code screens), never site-wide.
CONTENT_SECURITY_POLICY = {
    "DIRECTIVES": {
        "default-src": ["'self'"],
        "script-src": ["'self'"],
        "style-src": ["'self'"],
        # blob: lets the photo picker preview a file chosen on the device (URL.createObjectURL).
        "img-src": ["'self'", "data:", "blob:"],
        "font-src": ["'self'"],
        "connect-src": ["'self'"],
        "frame-ancestors": ["'none'"],
        "form-action": ["'self'"],
        "base-uri": ["'self'"],
        "object-src": ["'none'"],
    },
}

# Background tasks (ADR-0002).
HUEY = {
    "huey_class": env("HUEY_CLASS", default="huey.SqliteHuey"),
    "name": "modulis",
    "immediate": env.bool("HUEY_IMMEDIATE", default=False),
    "utc": True,
    "consumer": {"workers": 2, "worker_type": "thread"},
}
if HUEY["huey_class"] == "huey.SqliteHuey":
    HUEY["filename"] = str(BASE_DIR / "huey.sqlite3")
else:
    HUEY["url"] = env("REDIS_URL", default="redis://redis:6379/1")

# --- Business settings -----------------------------------------------------------------------

# One-time codes by WhatsApp or SMS (ADR-0004, ADR-0009). Channels are switched on/off in the
# admin control center (apps.platform); a channel is offered only if it is also configured here.
OTP_LENGTH = 6
OTP_TTL_SECONDS = 5 * 60
OTP_MAX_ATTEMPTS = 5
OTP_MAX_SENDS_PER_PHONE_PER_HOUR = 3
OTP_MAX_SENDS_PER_IP_PER_HOUR = 10
OTP_MAX_SENDS_PER_DAY_GLOBAL = env.int("OTP_MAX_SENDS_PER_DAY_GLOBAL", default=2000)
OTP_ALLOWED_PREFIXES = env.list("OTP_ALLOWED_PREFIXES", default=["+237"])
OTP_HMAC_KEY = env("OTP_HMAC_KEY", default=SECRET_KEY)
# Irreversible erasures need a phone proof (login or fresh code) younger than this (apps.accounts.reauth).
REAUTH_MAX_AGE_SECONDS = 10 * 60
SMS_BACKEND = env("SMS_BACKEND", default="apps.accounts.sms.ConsoleSmsBackend")
DEFAULT_PHONE_REGION = "CM"

# --- OTP providers (ADR-0009). Empty values = channel unavailable (never required). ---------------
# WhatsApp Cloud API (Meta): approved *authentication* template with a copy-code button.
WHATSAPP_ACCESS_TOKEN = env("WHATSAPP_ACCESS_TOKEN", default="")
WHATSAPP_PHONE_NUMBER_ID = env("WHATSAPP_PHONE_NUMBER_ID", default="")
WHATSAPP_API_VERSION = env("WHATSAPP_API_VERSION", default="v23.0")
WHATSAPP_OTP_TEMPLATE = env("WHATSAPP_OTP_TEMPLATE", default="")
WHATSAPP_OTP_LANGUAGE = env("WHATSAPP_OTP_LANGUAGE", default="fr")
# Firebase Authentication (phone provider): public web config + project id for ID-token checks.
FIREBASE_PROJECT_ID = env("FIREBASE_PROJECT_ID", default="")
FIREBASE_WEB_API_KEY = env("FIREBASE_WEB_API_KEY", default="")
FIREBASE_WEB_AUTH_DOMAIN = env("FIREBASE_WEB_AUTH_DOMAIN", default="")
FIREBASE_WEB_APP_ID = env("FIREBASE_WEB_APP_ID", default="")
FIREBASE_SDK_VERSION = "11.10.0"  # pinned: https://www.gstatic.com/firebasejs/<version>/…
FIREBASE_PENDING_TTL_SECONDS = 10 * 60  # browser flow allowed after our checks passed
FIREBASE_MAX_AUTH_AGE_SECONDS = 10 * 60  # an ID token must prove a phone verified just now

# Cloudflare Turnstile (bot challenge before sending an OTP). Empty = disabled (dev/tests).
TURNSTILE_SITE_KEY = env("TURNSTILE_SITE_KEY", default="")
TURNSTILE_SECRET_KEY = env("TURNSTILE_SECRET_KEY", default="")

# Cards (ADR-0005).
CARD_CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTVWXYZ"
CARD_CODE_LENGTH = 7
CARD_ACTIVATION_CODE_LENGTH = 8
CARD_ACTIVATION_MAX_ATTEMPTS_PER_IP_HOUR = 5

# SEO (§6 of the plan).
SEO_INDEXABLE_MIN_SCORE = 70
SEO_MIN_BIO_CHARS = 120
SEO_MIN_OWN_WORDS = 60
SEO_DIRECTORY_MIN_PROFILES = 3
SLUG_MAX_CHANGES_PER_YEAR = 3

# Indexing notifications with kliz (docs/etudes/kliz.md). Disabled outside production.
KLIZ_ENABLED = env.bool("KLIZ_ENABLED", default=False)
KLIZ_INDEXNOW_KEY = env("KLIZ_INDEXNOW_KEY", default="")
KLIZ_GSC_SITE = env("KLIZ_GSC_SITE", default="")
KLIZ_GSC_SERVICE_ACCOUNT_FILE = env("KLIZ_GSC_SERVICE_ACCOUNT_FILE", default="")

# Analytics: salt for daily visitor hashes (never store raw IPs).
ANALYTICS_SALT = env("ANALYTICS_SALT", default=SECRET_KEY)
# Direct peers allowed to set CF-Connecting-IP / X-Real-IP (e.g. the local Nginx: 127.0.0.1).
# Empty = forwarded headers are ignored. See apps.core.utils.client_ip.
TRUSTED_PROXY_IPS = env.list("TRUSTED_PROXY_IPS", default=[])

# Dedicated keys (rotating SECRET_KEY must never invalidate printed cards or erased-slug hashes).
CARD_ACTIVATION_KEY = env("CARD_ACTIVATION_KEY", default=SECRET_KEY)
SLUG_HASH_KEY = env("SLUG_HASH_KEY", default=SECRET_KEY)

# Staff sessions are short (pros stay logged in 30 days on their phone, staff 8 hours).
STAFF_SESSION_AGE = 8 * 60 * 60
ADMIN_LOGIN_MAX_ATTEMPTS_PER_HOUR = 10

ADMIN_URL = env("ADMIN_URL", default="gestion/")

# Two-factor authentication (TOTP) of every staff account on the admin (ADR-0010, docs/SECURITE-ADMIN.md).
# May be switched off in development only: production refuses to start without it (prod.py).
STAFF_2FA_REQUIRED = env.bool("STAFF_2FA_REQUIRED", default=True)
OTP_TOTP_ISSUER = "Modulis Profils"
OTP_ADMIN_HIDE_SENSITIVE_DATA = True  # never show TOTP secrets / QR codes in the device admin
STAFF_2FA_MAX_ATTEMPTS = 5  # per (user, IP) and per window, then locked
STAFF_2FA_WINDOW_SECONDS = 10 * 60

# Support contact shown in the pro space help page (E.164, WhatsApp). Empty = hidden.
SUPPORT_WHATSAPP = env("SUPPORT_WHATSAPP", default="")

# Legal pages (/cgu, /confidentialite, /mentions-legales, apps.legal). Empty fields are hidden on the
# pages; in production a system check (legal.W001) lists the identity fields still missing.
LEGAL_ENTITY_NAME = env("LEGAL_ENTITY_NAME", default="Modulis Tech")
LEGAL_FORM = env("LEGAL_FORM", default="")  # e.g. "SARL au capital de 1 000 000 FCFA"
LEGAL_RCCM = env("LEGAL_RCCM", default="")
LEGAL_NIU = env("LEGAL_NIU", default="")
LEGAL_ADDRESS = env("LEGAL_ADDRESS", default="")
LEGAL_EMAIL = env("LEGAL_EMAIL", default="hello@modulis.tech")
LEGAL_PHONE = env("LEGAL_PHONE", default="+237 6 78 23 96 36")
LEGAL_PUBLICATION_DIRECTOR = env("LEGAL_PUBLICATION_DIRECTOR", default="")
LEGAL_PRIVACY_EMAIL = env("LEGAL_PRIVACY_EMAIL", default="") or LEGAL_EMAIL
LEGAL_HOST_NAME = env("LEGAL_HOST_NAME", default="")
LEGAL_HOST_ADDRESS = env("LEGAL_HOST_ADDRESS", default="")
LEGAL_COURT_CITY = env("LEGAL_COURT_CITY", default="Douala")

# Host-side backups (docker/backup, docs/SAUVEGARDES.md). The web container mounts the backup folder
# read-only here to show the last backup on the admin index. Empty = no backup status shown.
BACKUP_STATUS_DIR = env("BACKUP_STATUS_DIR", default="")
BACKUP_MAX_AGE_HOURS = env.int("BACKUP_MAX_AGE_HOURS", default=26)

# Billing (Lot 8). Until a Mobile Money provider is wired, two development aids exist, both OFF
# outside DEBUG: the "demo" plan switch in /espace/abonnement (grants a paid plan without payment)
# and the local sandbox payment provider (trusts the status posted to its signed webhook).
BILLING_DEMO_MODE = env.bool("BILLING_DEMO_MODE", default=DEBUG)
BILLING_SANDBOX_ENABLED = env.bool("BILLING_SANDBOX_ENABLED", default=DEBUG)

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"simple": {"format": "{levelname} {asctime} {name} {message}", "style": "{"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "simple"}},
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {
        "django.db.backends": {"level": "WARNING"},
        "kliz": {"level": "INFO"},
    },
}
