"""Validate a short-lived dashboard voice ticket and redeem it once."""

from base64 import urlsafe_b64decode
import binascii
from hashlib import sha256
import hmac
import json
import re
from time import time

PROTOCOL = "bugsy-dashboard-test.v1"
SIGNING_PREFIX = b"bugsy-dashboard-test.v1."
NONCE = re.compile(r"[a-f0-9-]{36}")


async def redeem_dashboard_voice_ticket(ticket, origin, secret, redis):
    if not isinstance(ticket, str) or len(ticket) > 1024 or not origin or len(secret) < 32 or redis is None:
        return False
    payload, _, signature = ticket.partition(".")
    signed = hmac.new(secret.encode(), SIGNING_PREFIX + payload.encode(), sha256).hexdigest()
    if not hmac.compare_digest(signed.encode(), signature.encode()):
        return False
    try:
        claims = json.loads(urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (ValueError, binascii.Error):
        return False
    if not isinstance(claims, dict) or claims.get("origin") != origin:
        return False
    now = int(time())
    expiry, nonce = claims.get("exp"), claims.get("nonce")
    if type(expiry) is not int or not now < expiry <= now + 50:
        return False
    if not isinstance(nonce, str) or not NONCE.fullmatch(nonce):
        return False
    return bool(await redis.set("bugsy:dashboard-voice:" + nonce, "1", nx=True, ex=expiry - now))
