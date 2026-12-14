from urllib.parse import urlsplit
from cryptography.fernet import Fernet

from .settings import *

DEBUG = False
if len(SECRET_KEY) < 50 or len(set(SECRET_KEY)) < 20:
    raise ImproperlyConfigured("Set a randomly generated production signing key of at least 50 characters")
if "*" in ALLOWED_HOSTS or any(not host or host.startswith(".") or "/" in host for host in ALLOWED_HOSTS):
    raise ImproperlyConfigured("Use explicit production hostnames")
origin = urlsplit(required_env("QASSESS_PUBLIC_URL"))
if (
    origin.scheme != "https" or origin.hostname not in ALLOWED_HOSTS
    or origin.path not in ("", "/") or origin.query or origin.fragment or origin.username or origin.password
):
    raise ImproperlyConfigured("QASSESS_PUBLIC_URL must be an allowed HTTPS origin")

SECRET_KEY_FALLBACKS = env_list("DJANGO_SECRET_KEY_FALLBACKS")
if QASSESS_MFA_REQUIRED or QASSESS_MFA_KEY:
    try:
        Fernet(QASSESS_MFA_KEY)
    except (ValueError, TypeError) as error:
        raise ImproperlyConfigured("Set a valid independent MFA encryption key") from error
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = True
SECURE_HSTS_SECONDS = int(os.getenv("DJANGO_HSTS_SECONDS", "3600"))
SECURE_HSTS_INCLUDE_SUBDOMAINS = os.getenv("DJANGO_HSTS_INCLUDE_SUBDOMAINS", "0") == "1"
SECURE_REFERRER_POLICY = "same-origin"
SESSION_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_AGE = 12 * 60 * 60
CSRF_COOKIE_SECURE = True
CSRF_TRUSTED_ORIGINS = [QASSESS_PUBLIC_URL]
CORS_ALLOWED_ORIGINS = []
DATA_UPLOAD_MAX_MEMORY_SIZE = 8 * 1024 * 1024
QASSESS_TRUST_EDGE_IP = True
QASSESS_ATOMIC_THROTTLES = True
QASSESS_STAFF_IDLE_SECONDS = 30 * 60
QASSESS_STAFF_MAX_AGE_SECONDS = 12 * 60 * 60

CACHES = {"default": {
    "BACKEND": "django.core.cache.backends.redis.RedisCache",
    "LOCATION": required_env("QASSESS_CACHE_URL"),
    "OPTIONS": {"socket_timeout": 2, "socket_connect_timeout": 2},
}}
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
MIDDLEWARE = [
    "config.operations.RequestEvents",
    *MIDDLEWARE[:1],
    "whitenoise.middleware.WhiteNoiseMiddleware",
    *MIDDLEWARE[1:],
    "config.operations.StaffSessionPolicy",
]
AUTH_PASSWORD_VALIDATORS[1]["OPTIONS"] = {"min_length": 14}
LOGGING = {
    "version": 1, "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}, "discard": {"class": "logging.NullHandler"}},
    "loggers": {
        "qassess": {"handlers": ["console"], "level": "INFO", "propagate": False},
        "django.request": {"handlers": ["discard"], "propagate": False},
        "django.security": {"handlers": ["discard"], "propagate": False},
    },
}
