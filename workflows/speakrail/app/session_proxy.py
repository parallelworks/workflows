"""Accepts ACTIVATE's session proxy on the live API, in place of Speakrail's own bearer token.

Behind a pw endpoint, the session proxy authenticates every request, removes the platform credential it came with, and adds its own
signed token in X-PW-User-Token, which names the person and the endpoint. Such a request is let in when the token is signed by the
platform's key, is current, is for this endpoint, and names the person who runs it. Nothing else of the request is believed: the header
alone can be sent by anyone who reaches the port. Without SPEAKRAIL_ACTIVATE_HOST and SPEAKRAIL_ACTIVATE_ENDPOINT (<owner>/<name>),
which the speakrail workflow sets, no request is let in this way, and Speakrail's own token is asked for as always.

The token is RS256, and checking a signature needs no secret, so it is done here with Python's integers rather than a new dependency.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import json
import os
import time

HEADER = "X-PW-User-Token"
ISSUER = "pw-session-proxy"
KEYS_PATH = "/api/platform/keys"
KEYS_FOR_S = 600.0                                     # how long the platform's keys are kept
KEYS_AGAIN_S = 30.0                                    # and how soon they are fetched again, for a key they don't have
LEEWAY_S = 5.0
SHA256_INFO = bytes.fromhex("3031300d060960864801650304020105000420")     # the DigestInfo of RFC 8017, 9.2


class Refused(Exception):
    pass


def unb64(s: str) -> bytes:
    try:
        return base64.b64decode(s + "=" * (-len(s) % 4), altchars=b"-_", validate=True)
    except (binascii.Error, ValueError):
        raise Refused("not base64") from None


def signed_by(key: dict, signed: bytes, signature: bytes) -> bool:
    """RSASSA-PKCS1-v1_5 with SHA-256: the whole encoded message is rebuilt and compared, never parsed"""
    n, e = (int.from_bytes(unb64(str(key.get(k, ""))), "big") for k in ("n", "e"))
    size = (n.bit_length() + 7) // 8
    if n.bit_length() < 2048 or e < 3 or len(signature) != size:
        return False
    s = int.from_bytes(signature, "big")
    if s >= n:
        return False
    digest = SHA256_INFO + hashlib.sha256(signed).digest()
    return pow(s, e, n).to_bytes(size, "big") == b"\x00\x01" + b"\xff" * (size - len(digest) - 3) + b"\x00" + digest


def check(token: str, keys: list[dict], endpoint: str, now: float) -> None:
    """raises Refused unless token is the session proxy's, for the owner of endpoint (<owner>/<name>) at that endpoint"""
    parts = token.split(".")
    if len(parts) != 3:
        raise Refused("not a JWT")
    try:
        head, claims = json.loads(unb64(parts[0])), json.loads(unb64(parts[1]))
    except (ValueError, RecursionError):
        raise Refused("not a JWT") from None
    if not isinstance(head, dict) or not isinstance(claims, dict) or head.get("alg") != "RS256" or "crit" in head:
        raise Refused("not an RS256 JWT")
    signed, signature = f"{parts[0]}.{parts[1]}".encode(), unb64(parts[2])
    if not any(k.get("kty") == "RSA" and k.get("kid") == head.get("kid") and signed_by(k, signed, signature) for k in keys):
        raise Refused("not signed by the platform")
    if claims.get("iss") != ISSUER:
        raise Refused("not the session proxy's")
    exp, nbf = claims.get("exp"), claims.get("nbf", 0)
    if type(exp) not in (int, float) or type(nbf) not in (int, float) or not nbf - LEEWAY_S <= now < exp + LEEWAY_S:
        raise Refused("expired, or not valid yet")
    aud = claims.get("aud")
    if f"session:{endpoint}" not in ([aud] if isinstance(aud, str) else aud if isinstance(aud, list) else []):
        raise Refused("for another session")
    if claims.get("sub") != f"user:{endpoint.partition('/')[0]}":
        raise Refused("someone else's")


class Keys:
    """the platform's signing keys"""

    def __init__(self):
        self.keys: list[dict] = []
        self.at = float("-inf")
        self.lock = asyncio.Lock()

    async def of(self, host: str, kid) -> list[dict]:
        async with self.lock:
            age = time.monotonic() - self.at
            if age > KEYS_FOR_S or (age > KEYS_AGAIN_S and not any(k.get("kid") == kid for k in self.keys)):
                self.keys = await fetch(f"https://{host}{KEYS_PATH}")
                self.at = time.monotonic()
            return self.keys


async def fetch(url: str) -> list[dict]:
    from aiohttp import ClientSession, ClientTimeout
    async with ClientSession(timeout=ClientTimeout(total=5), trust_env=True) as http, http.get(url, allow_redirects=False) as r:
        if r.status != 200:
            raise Refused(f"the platform's keys answered {r.status}")
        keys = (await r.json(content_type=None)).get("keys")
        return [k for k in keys if isinstance(k, dict)]


KEYS = Keys()


def kid_of(token: str):
    try:
        return json.loads(unb64(token.split(".", 1)[0])).get("kid")
    except (ValueError, AttributeError, RecursionError, Refused):
        return None


async def accepted(request) -> bool:
    host, endpoint = os.environ.get("SPEAKRAIL_ACTIVATE_HOST", ""), os.environ.get("SPEAKRAIL_ACTIVATE_ENDPOINT", "")
    owner, _, name = endpoint.partition("/")
    tokens = request.headers.getall(HEADER, [])
    if not host or not owner or not name or len(tokens) != 1:
        return False
    try:
        check(tokens[0], await KEYS.of(host, kid_of(tokens[0])), endpoint, time.time())
        return True
    except Refused as e:
        print(f"live API: a session proxy token was refused: {e}", flush=True)
    except Exception as e:                             # the platform not answering: refused, never let in
        print(f"live API: the platform's keys could not be read: {type(e).__name__}: {e}", flush=True)
    return False
