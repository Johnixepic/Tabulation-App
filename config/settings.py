"""Django settings for the Local Tabulation app."""
import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

# Frozen-app path overrides, set by packaging/windows/entry.py before django.setup().
# In a PyInstaller build the code tree lives read-only in sys._MEIPASS while user data
# (.env, db.sqlite3, staticfiles/, media/) must stay writable next to the exe. Plain dev
# runs leave both vars unset and everything resolves under BASE_DIR as before.
APP_DIR = Path(os.environ.get("TABULATION_APP_DIR") or BASE_DIR)
BUNDLE_DIR = Path(os.environ.get("TABULATION_BUNDLE_DIR") or BASE_DIR)

load_dotenv(APP_DIR / ".env")


# SECURITY WARNING: keep the secret key secret in production.
SECRET_KEY = os.environ.get(
    "DJANGO_SECRET_KEY",
    "django-insecure-change-me-in-production-please-set-a-real-key",
)

DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"

# PROTOTYPE (throwaway setup-workflow exploration, ?variant=A|B|C|D): only
# active when this explicit env flag is set. Never on by default / in
# production. See tabapp/context_processors.py, setup_prototype.py and the
# setup_proto.css/js + admin_*_proto_*.html files.
SETUP_PROTOTYPE = os.environ.get("TABULATION_SETUP_PROTO") == "1"

# LAN-only: accept any host on the local network.
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "*").split(",")


# Applications
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Third-party / local
    "channels",
    "tabapp",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # Whitenoise serves collected static files when DEBUG=0 (LAN event server).
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

# LAN-only appliance served over plain HTTP: the Cross-Origin-Opener-Policy
# header is ignored by browsers on non-secure origins and only generates
# console warnings. Disable it (None = don't send the header at all).
SECURE_CROSS_ORIGIN_OPENER_POLICY = None

ROOT_URLCONF = "config.urls"


TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BUNDLE_DIR / "tabapp" / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "tabapp.context_processors.brand_context",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"


# Database: SQLite with WAL + concurrency pragmas (see research #05).
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": APP_DIR / "db.sqlite3",
        "OPTIONS": {
            # Singular `init_command` is Django's supported hook (semicolon-separated SQL,
        # executed via cursor.execute() after connect). Plural `init_commands` is not a
        # recognized OPTIONS key and is passed straight to sqlite3.connect(), which crashes.
        "init_command": (
            "PRAGMA journal_mode=WAL; "
            "PRAGMA busy_timeout=5000; "
            "PRAGMA synchronous=NORMAL; "
            "PRAGMA foreign_keys=ON;"
        ),
        },
    }
}


# Passwords: Django's standard validator set (min length lowered to 6 for LAN judges).
# NOTE: the setting key is AUTH_PASSWORD_VALIDATORS; a bare PASSWORD_VALIDATORS is ignored.
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 6},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]


# Internationalization
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True


# Static + media (logos etc.)
STATIC_URL = "static/"
STATIC_ROOT = APP_DIR / "staticfiles"
STATICFILES_DIRS = [BUNDLE_DIR / "tabapp" / "static"]

MEDIA_URL = "media/"
MEDIA_ROOT = APP_DIR / "media"


DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_USER_MODEL = "tabapp.User"

# The app owns its login route at /login/ (named "login"); use it as the auth redirect target.
LOGIN_URL = "/login/"


# Live board is staff-only (admin + staff may view). Board visibility setting lives in Brand.
LIVE_BOARD_PUBLIC_DEFAULT = False

SESSION_COOKIE_AGE = 60 * 60 * 8  # 8h sessions for judges/admin.


# Channels / live board: single ASGI process on the LAN (InMemoryChannelLayer).
CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels.layers.InMemoryChannelLayer",
    }
}
