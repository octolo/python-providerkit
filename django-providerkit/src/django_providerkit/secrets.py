"""Keep the keys of the APIs encrypted, each one tied to the site it was typed for."""

import base64
import json
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from django.conf import settings
from django.utils.translation import gettext as _

_INFO = b"django-providerkit-api"


class SecretError(Exception):
    """The key cannot be used and has to be typed again."""


def _fernet():
    """The first key encrypts, and every key can decrypt."""
    keys = getattr(settings, "PROVIDERKIT_API_ENCRYPTION_KEYS", None) or [
        settings.SECRET_KEY,
        *settings.SECRET_KEY_FALLBACKS,
    ]
    return MultiFernet(
        Fernet(
            base64.urlsafe_b64encode(
                HKDF(algorithm=SHA256(), length=32, salt=None, info=_INFO).derive(
                    key.encode()
                )
            )
        )
        for key in keys
    )


def site_of(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}".lower()


def encrypt(secret: str, url: str) -> str:
    return _fernet().encrypt(json.dumps([site_of(url), secret]).encode()).decode()


def decrypt(token: str, url: str) -> str:
    try:
        site, secret = json.loads(_fernet().decrypt(token.encode()))
    except InvalidToken:
        raise SecretError(
            _(
                "The key can no longer be read, because the encryption key of this server "
                "has changed. Type it again."
            )
        ) from None
    if site != site_of(url):
        # Otherwise whoever can edit the address could have the key sent to their own site.
        raise SecretError(
            _("The key was typed for %(site)s. Type it again for %(new_site)s.")
            % {"site": site, "new_site": site_of(url)}
        )
    return secret
