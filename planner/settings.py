import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "spotter-local-development")
DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"
if not DEBUG and SECRET_KEY == "spotter-local-development":
    raise RuntimeError("Set DJANGO_SECRET_KEY before running with DJANGO_DEBUG=0.")
ALLOWED_HOSTS = os.environ.get(
    "DJANGO_ALLOWED_HOSTS", "127.0.0.1,localhost,[::1]"
).split(",")
ROOT_URLCONF = "planner.urls"
WSGI_APPLICATION = "planner.wsgi.application"
INSTALLED_APPS = ["django.contrib.staticfiles", "rest_framework", "planner"]
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "UNAUTHENTICATED_USER": None,
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "URL_FORMAT_OVERRIDE": None,
}
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.getenv("POSTGRES_DB", "spotter"),
        "USER": os.getenv("POSTGRES_USER", "spotter"),
        "PASSWORD": os.getenv("POSTGRES_PASSWORD", "spotter"),
        "HOST": os.getenv("POSTGRES_HOST", "127.0.0.1"),
        "PORT": os.getenv("POSTGRES_PORT", "5432"),
    }
}
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
]
if not DEBUG:
    MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")
TEMPLATES = [
    {"BACKEND": "django.template.backends.django.DjangoTemplates", "APP_DIRS": True}
]
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / ".cache" / "static"
OSRM_BASE_URL = os.environ.get(
    "OSRM_BASE_URL", "https://routing.openstreetmap.de/routed-car"
).rstrip("/")
ROUTING_CACHE = BASE_DIR / ".cache" / "routes"
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "OPTIONS": {"MAX_ENTRIES": 64},
    },
    "roads": {
        "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
        "LOCATION": ROUTING_CACHE / "responses",
    },
}
FUEL_PRICE_FILE = Path(
    os.environ.get("FUEL_PRICE_FILE", BASE_DIR / "data" / "fuel-prices.csv")
)
