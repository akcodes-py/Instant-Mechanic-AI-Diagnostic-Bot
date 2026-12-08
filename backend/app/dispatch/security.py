"""Signed offer links.

The mechanic receives a link/token that proves *this* offer was addressed to
*them*. It is an HMAC over (offer_id, mechanic_id, expiry) - no database lookup,
no JWT library, no shared session. Phase 4 replaces it with Cognito, but the
token remains the deep-link credential because the link must work from SMS.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import logging

logger = logging.getLogger(__name__)

_DEV_SECRET = "dev-insecure-offer-signing-secret"


class SigningUnavailable(RuntimeError):
    """Raised when production runs without a configured signing secret."""


def _secret() -> str:
    from app.config import settings

    if settings.DISPATCH_SIGNING_SECRET:
        return settings.DISPATCH_SIGNING_SECRET
    if settings.DEBUG:
        return _DEV_SECRET
    raise SigningUnavailable(
        "DISPATCH_SIGNING_SECRET must be set when DEBUG is false"
    )


def _digest(offer_id: str, mechanic_id: str, expires_at: int) -> str:
    message = f"{offer_id}|{mechanic_id}|{int(expires_at)}".encode()
    signature = hmac.new(_secret().encode(), message, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(signature).decode().rstrip("=")


def make_offer_token(offer_id: str, mechanic_id: str, expires_at: int) -> str:
    return _digest(offer_id, mechanic_id, expires_at)


def verify_offer_token(
    token: str | None, offer_id: str, mechanic_id: str, expires_at: int
) -> bool:
    if not token or not mechanic_id:
        return False
    try:
        expected = _digest(offer_id, mechanic_id, expires_at)
    except SigningUnavailable:
        logger.error("offer token verification attempted without a signing secret")
        return False
    return hmac.compare_digest(expected, token)
