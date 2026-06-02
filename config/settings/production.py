"""
Paramètres de production.
Utiliser : DJANGO_SETTINGS_MODULE=config.settings.production
"""

from .base import *  # noqa

# ---------------------------------------------------------------------------
# Sécurité renforcée
# ---------------------------------------------------------------------------
DEBUG = False

SECURE_BROWSER_XSS_FILTER = True
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'

# HTTPS uniquement (activer derrière un reverse-proxy SSL)
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SECURE_SSL_REDIRECT = True

SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = True

# ---------------------------------------------------------------------------
# CORS production (uniquement les origines autorisées)
# ---------------------------------------------------------------------------
CORS_ALLOW_ALL_ORIGINS = False
