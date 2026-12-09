"""session_proxy.py: which tokens let a request in. python3 test_session_proxy.py (needs openssl, for a key to sign with)"""
import asyncio
import base64
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))
import session_proxy as sp  # noqa: E402

ENDPOINT = "Ada.Lovelace/speakrail-speakrail-00001"
DIR = tempfile.TemporaryDirectory()


def b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def openssl(*args, data=b"") -> bytes:
    return subprocess.run(["openssl", *args], input=data, capture_output=True, check=True).stdout


def make_key(name: str, bits: int = 2048) -> dict:
    path = os.path.join(DIR.name, name)
    openssl("genrsa", "-out", path, str(bits))
    n = bytes.fromhex(openssl("rsa", "-in", path, "-noout", "-modulus").decode().strip().partition("=")[2])
    return {"path": path, "jwk": {"kty": "RSA", "kid": name, "use": "sig", "alg": "RS256", "n": b64(n), "e": "AQAB"}}


KEY, OTHER, SMALL = make_key("k1"), make_key("k2"), make_key("k3", 1024)
NOW = time.time()
GOOD = {"iss": "pw-session-proxy", "sub": "user:Ada.Lovelace", "exp": NOW + 300, "iat": NOW, "nbf": NOW,
        "aud": ["session:0123456789ab", "session:" + ENDPOINT]}


def token(claims=None, head=None, key=KEY, digest="-sha256") -> str:
    h = {"alg": "RS256", "kid": key["jwk"]["kid"], "typ": "JWT", **(head or {})}
    signed = b64(json.dumps(h).encode()) + "." + b64(json.dumps({**GOOD, **(claims or {})}).encode())
    return signed + "." + b64(openssl("dgst", digest, "-sign", key["path"], data=signed.encode()))


class Headers(dict):
    def getall(self, name, default):
        return self.get(name, default)


class Request:
    def __init__(self, *tokens):
        self.headers = Headers({sp.HEADER: list(tokens)} if tokens else {})


class Check(unittest.TestCase):
    keys = [OTHER["jwk"], KEY["jwk"]]

    def refused(self, tok, why, keys=None, now=NOW, endpoint=ENDPOINT):
        with self.assertRaises(sp.Refused) as e:
            sp.check(tok, self.keys if keys is None else keys, endpoint, now)
        self.assertIn(why, str(e.exception))

    def test_good(self):
        sp.check(token(), self.keys, ENDPOINT, NOW)
        sp.check(token({"aud": "session:" + ENDPOINT}), self.keys, ENDPOINT, NOW)

    def test_signature(self):
        good = token()
        head, claims, sig = good.split(".")
        owner = b64(json.dumps({**GOOD, "sub": "user:Charles"}).encode())
        for bad in (f"{head}.{owner}.{sig}", f"{head}.{claims}.", f"{head}.{claims}.{b64(bytes(256))}",
                    f"{head}.{claims}.{b64(bytes(255) + bytes([1]))}", f"{head}.{claims}.{b64(b'x' * 257)}"):
            self.refused(bad, "not signed")
        self.refused(token(digest="-sha512"), "not signed")
        self.refused(good, "not signed", keys=[])
        self.refused(good, "not signed", keys=[OTHER["jwk"]])
        self.refused(token(key=OTHER, head={"kid": "k1"}), "not signed")
        self.refused(token(key=SMALL), "not signed", keys=[SMALL["jwk"]])
        # a key's own modulus, or more, as the signature
        n = base64.urlsafe_b64decode(KEY["jwk"]["n"] + "==")
        self.refused(f"{head}.{claims}.{b64(n)}", "not signed")

    def test_algorithm(self):
        for alg in ("none", "HS256", "RS512", "PS256", None):
            self.refused(token(head={"alg": alg}), "RS256")
        self.refused(token(head={"crit": ["x"]}), "RS256")

    def test_not_a_token(self):
        for bad in ("", "x", "a.b.c", "..", "é.é.é", b64(b"[]") + "." + b64(b"[]") + ".x", "." * 50):
            with self.assertRaises(sp.Refused):
                sp.check(bad, self.keys, ENDPOINT, NOW)

    def test_issuer(self):
        for iss in ("pw", "", None):
            self.refused(token({"iss": iss}), "session proxy")

    def test_time(self):
        self.refused(token(), "expired", now=NOW + 400)
        self.refused(token({"nbf": NOW + 60}), "expired")
        for exp in (None, "soon", True, float("nan")):
            self.refused(token({"exp": exp}), "expired")

    def test_endpoint(self):
        for aud in ([], None, {}, "session:Ada.Lovelace/other", ["session:0123456789ab"], ["session:Charles/speakrail-speakrail-00001"]):
            self.refused(token({"aud": aud}), "another session")

    def test_person(self):
        for sub in ("user:Charles", "Ada.Lovelace", "user:ada.lovelace", "instance:Ada.Lovelace", None):
            self.refused(token({"sub": sub}), "someone else")


class Accepted(unittest.TestCase):
    def setUp(self):
        self.fetched, self.fail = 0, False
        sp.KEYS = sp.Keys()

        async def fetch(url):
            self.assertEqual(url, "https://platform.example/api/platform/keys")
            self.fetched += 1
            if self.fail:
                raise OSError("no route")
            return [KEY["jwk"]]
        sp.fetch = fetch
        os.environ.update(SPEAKRAIL_ACTIVATE_HOST="platform.example", SPEAKRAIL_ACTIVATE_ENDPOINT=ENDPOINT)

    def ask(self, *tokens):
        return asyncio.run(sp.accepted(Request(*tokens)))

    def test_owner(self):
        self.assertTrue(self.ask(token()))
        self.assertTrue(self.ask(token()))
        self.assertEqual(self.fetched, 1)

    def test_others(self):
        self.assertFalse(self.ask(token({"sub": "user:Charles"})))
        self.assertFalse(self.ask(token(key=OTHER)))
        self.assertFalse(self.ask(token(key=OTHER)))
        self.assertEqual(self.fetched, 1)              # an unknown key does not have the platform asked each time

    def test_no_or_two_tokens(self):
        self.assertFalse(self.ask())
        self.assertFalse(self.ask(token(), token()))
        self.assertEqual(self.fetched, 0)

    def test_not_behind_an_endpoint(self):
        for k in ("SPEAKRAIL_ACTIVATE_HOST", "SPEAKRAIL_ACTIVATE_ENDPOINT"):
            kept = os.environ.pop(k)
            self.assertFalse(self.ask(token()))
            os.environ[k] = kept
        for half in ("Ada.Lovelace", "/speakrail", "Ada.Lovelace/"):
            os.environ["SPEAKRAIL_ACTIVATE_ENDPOINT"] = half
            self.assertFalse(self.ask(token({"aud": "session:" + half, "sub": "user:" + half.partition("/")[0]})))

    def test_platform_down(self):
        self.fail = True
        self.assertFalse(self.ask(token()))
        self.fail = False
        self.assertTrue(self.ask(token()))


if __name__ == "__main__":
    unittest.main()
