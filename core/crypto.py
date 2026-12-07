# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Palautettavien integraatiosalaisuuksien (yhteyksien tokenit, tilausten HMAC-salaisuudet) salaus kantaan.
Avain johdetaan SECRET_KEY:stä: jos SECRET_KEY vaihtuu, salaisuudet on syötettävä uudelleen."""
import base64
import hashlib

from django.conf import settings

PREFIX = "enc:"


def _fernet():
    from cryptography.fernet import Fernet
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(("bepcis-secrets:" + settings.SECRET_KEY).encode()).digest()))


def encrypt(raw: str) -> str:
    if not raw:
        return ""
    return PREFIX + _fernet().encrypt(raw.encode()).decode()


def decrypt(stored: str) -> str:
    """Tyhjä, jos arvoa ei voi purkaa (SECRET_KEY vaihtunut); salaamaton vanha arvo palautetaan sellaisenaan."""
    if not stored:
        return ""
    if not stored.startswith(PREFIX):
        return stored
    from cryptography.fernet import InvalidToken
    try:
        return _fernet().decrypt(stored[len(PREFIX):].encode()).decode()
    except InvalidToken:
        return ""
