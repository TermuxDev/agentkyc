"""
Paramètres de développement local.
Utiliser : DJANGO_SETTINGS_MODULE=config.settings.development
"""

from .base import *  # noqa

# Désactiver les redirections HTTPS en local
SECURE_SSL_REDIRECT = False
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
SECURE_HSTS_SECONDS = 0
