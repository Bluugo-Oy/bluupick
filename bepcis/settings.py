# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Bluupick – asetukset. Kaikki ympäristökohtainen tulee .env:stä (compose)."""
import os
from pathlib import Path
from urllib.parse import urlsplit

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("BEPCIS_DATA", BASE_DIR / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)



def _secret_key():
    """BEPCIS_SECRET_KEY .env:stä; muuten satunnainen avain luodaan kerran data-kansioon (600)."""
    key = os.environ.get("BEPCIS_SECRET_KEY", "").strip()
    if key:
        return key
    f = Path(os.environ.get("BEPCIS_SECRET_FILE") or DATA_DIR / "secret_key")
    if not f.exists():
        import secrets
        fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(secrets.token_urlsafe(50))
    return f.read_text().strip()


SECRET_KEY = _secret_key()
DEBUG = os.environ.get("BEPCIS_DEBUG", "0") == "1"


def _flag(name, default):
    return os.environ.get(name, "1" if default else "0") == "1"


# Sisäverkon ja localhostin osoitteet tilauksissa ja yhteyksissä (SSRF-suoja). Oletus pois; paikallisessa kehityksessä,
# jossa instanssit kutsuvat toisiaan samassa verkossa, BEPCIS_ALLOW_PRIVATE_URLS=1.
ALLOW_PRIVATE_URLS = _flag("BEPCIS_ALLOW_PRIVATE_URLS", False)
ADMIN_PASSWORD = os.environ.get("BEPCIS_ADMIN_PASSWORD", "")   # ensimmäinen pääkäyttäjä admin (luodaan vain, jos pääkäyttäjää ei ole)
RETENTION_MONTHS = int(os.environ.get("BEPCIS_RETENTION_MONTHS", "24"))   # skannaukset ja AI-lokit
SCAN_RATE_SECONDS = int(os.environ.get("BEPCIS_SCAN_RATE_SECONDS", "600"))   # sama erä + selain lasketaan kerran
PORT = int(os.environ.get("BEPCIS_PORT", "8000"))
# Julkinen osoite, jolla selaimet ja QR-koodit tavoittavat palvelun (esim. https://epcis.example.com).
PUBLIC_URL = os.environ.get("BEPCIS_PUBLIC_URL", f"http://localhost:{PORT}").rstrip("/")
_public_host = urlsplit(PUBLIC_URL).hostname or "localhost"
# Oletukset johdetaan julkisesta osoitteesta; localhost ja 127.0.0.1 kontin terveystarkistusta varten.
ALLOWED_HOSTS = [h.strip() for h in os.environ.get("BEPCIS_ALLOWED_HOSTS", f"{_public_host},localhost,127.0.0.1").split(",") if h.strip()]
CSRF_TRUSTED_ORIGINS = [o.strip() for o in os.environ.get("BEPCIS_CSRF_ORIGINS", "{0.scheme}://{0.netloc}".format(urlsplit(PUBLIC_URL))).split(",") if o.strip()]
# Ruudulla näytettävä osoite, jos se poikkeaa julkisesta; linkit ja QR käyttävät aina PUBLIC_URLia.
DISPLAY_URL = (os.environ.get("BEPCIS_DISPLAY_URL") or PUBLIC_URL).rstrip("/")
# Sijainnin alueen piirtokartan taustakartta (Leaflet). Oletus OpenStreetMapin karttatiilet, joiden käytössä
# noudatetaan OSM:n tile usage policya ja mainitaan lähde; tyhjä = ei karttaa, alue annetaan vain tekstinä.
MAP_TILES = os.environ.get("BEPCIS_MAP_TILES", "https://tile.openstreetmap.org/{z}/{x}/{y}.png")
MAP_ATTRIBUTION = os.environ.get("BEPCIS_MAP_ATTRIBUTION",
                                 '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors')

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "core",
    "epcis",
    "passport",
    "mobile",
    "assistant",
    "chain",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "bepcis.urls"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [BASE_DIR / "templates"],
    "APP_DIRS": True,
    "OPTIONS": {
        "context_processors": [
            "django.template.context_processors.request",
            "django.template.context_processors.i18n",
            "django.contrib.auth.context_processors.auth",
            "django.contrib.messages.context_processors.messages",
            "core.context.site",
        ],
        "builtins": ["django.templatetags.i18n", "django.templatetags.static", "django.templatetags.l10n", "core.templatetags.ui"],
    },
}]
WSGI_APPLICATION = "bepcis.wsgi.application"

DATABASES = {"default": {
    "ENGINE": "django.db.backends.sqlite3",
    "NAME": DATA_DIR / "bepcis.sqlite3",
    "OPTIONS": {"timeout": 20, "init_command": "PRAGMA journal_mode=WAL;"},
}}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
# Kirjautumisen jarru: näin monta epäonnistunutta yritystä (tunnus + IP) 15 minuutissa, sitten tauko.
LOGIN_MAX_FAILURES = int(os.environ.get("BEPCIS_LOGIN_MAX_FAILURES", "10"))
LOGIN_URL = "core:login"
LOGIN_REDIRECT_URL = "core:home"
LOGOUT_REDIRECT_URL = "core:login"

LANGUAGE_CODE = "fi"
LANGUAGES = [("fi", "Suomi"), ("en", "English"), ("sv", "Svenska"), ("de", "Deutsch")]
LOCALE_PATHS = [BASE_DIR / "locale"]
TIME_ZONE = os.environ.get("BEPCIS_TIME_ZONE", "Europe/Helsinki")
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = DATA_DIR / "static"
STATICFILES_DIRS = [BASE_DIR / "static"]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}
WHITENOISE_USE_FINDERS = True
STATIC_VERSION = "47"

# Evästeet erotetaan selaimessa vain osoitteen mukaan, ei portin: jos samalla koneella on useita instansseja
# (eri porteissa), samannimiset evästeet ylikirjoittavat toisensa -> uloskirjaus ja
# CSRF-virhe. Siksi nimessä on portti (tai BEPCIS_COOKIE_PREFIX).
COOKIE_PREFIX = os.environ.get("BEPCIS_COOKIE_PREFIX") or f"bepcis{PORT}"
SESSION_COOKIE_NAME = f"{COOKIE_PREFIX}_session"
CSRF_COOKIE_NAME = f"{COOKIE_PREFIX}_csrf"
DATA_UPLOAD_MAX_MEMORY_SIZE = 20 * 1024 * 1024
X_FRAME_OPTIONS = "SAMEORIGIN"   # marjapassin esikatselu näytetään omassa kehyksessä
CSRF_COOKIE_HTTPONLY = True       # JS lukee tokenin sivulta (data-csrf), ei evästeestä
SESSION_COOKIE_AGE = 12 * 3600
SECURE_REFERRER_POLICY = "same-origin"   # karttatiilet lähettävät oman Refererin (OSM tile usage policy vaatii sen, muuten "Access blocked")
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
# Tuotannossa HTTPS: BEPCIS_HTTPS=1 (evästeet vain HTTPS:llä) ja tarvittaessa HSTS-aika sekunteina.
BEHIND_PROXY = os.environ.get("BEPCIS_BEHIND_PROXY", "0") == "1"
if os.environ.get("BEPCIS_HTTPS", "0") == "1":
    SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = int(os.environ.get("BEPCIS_HSTS_SECONDS", "0"))
    if os.environ.get("BEPCIS_BEHIND_PROXY", "0") == "1":
        SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
AI_MODEL = os.environ.get("BEPCIS_AI_MODEL", "claude-opus-5-5")

LOGGING = {
    "version": 1, "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}
