"""A local RSA key pair and JWKS, standing in for Apple's and Google's published keys."""

import json
import time

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

PRIVATE = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER = rsa.generate_private_key(public_exponent=65537, key_size=2048)
KID = "test-key-1"


def jwks(private=PRIVATE, kid=KID) -> dict:
    jwk = json.loads(RSAAlgorithm.to_jwk(private.public_key()))
    jwk.update(kid=kid, alg="RS256", use="sig")
    return {"keys": [jwk]}


def token(iss, aud, sub="000123.abc", private=PRIVATE, kid=KID, expires_in=600, **claims) -> str:
    now = int(time.time())
    payload = {"iss": iss, "aud": aud, "sub": sub, "iat": now, "exp": now + expires_in, **claims}
    return jwt.encode(payload, private, algorithm="RS256", headers={"kid": kid})


def jwks_transport(counter: dict | None = None, keys: dict | None = None) -> httpx.MockTransport:
    def handler(request):
        if counter is not None:
            counter[str(request.url)] = counter.get(str(request.url), 0) + 1
        return httpx.Response(200, json=keys or jwks())

    return httpx.MockTransport(handler)
