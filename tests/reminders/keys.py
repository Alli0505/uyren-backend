"""Throwaway keys made at test time: no real APNs or FCM credentials ever enter the repository."""

import json
from functools import cache

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa

_PEM = serialization.Encoding.PEM
_PKCS8 = serialization.PrivateFormat.PKCS8
_NONE = serialization.NoEncryption()


@cache
def ec_key() -> ec.EllipticCurvePrivateKey:
    return ec.generate_private_key(ec.SECP256R1())


@cache
def rsa_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def p8_pem() -> str:
    return ec_key().private_bytes(_PEM, _PKCS8, _NONE).decode()


def rsa_pem() -> str:
    return rsa_key().private_bytes(_PEM, _PKCS8, _NONE).decode()


def service_account(**overrides) -> str:
    account = {
        "type": "service_account",
        "project_id": "uyren-test",
        "private_key_id": "kid-1",
        "private_key": rsa_pem(),
        "client_email": "push@uyren-test.iam.gserviceaccount.com",
        "token_uri": "https://oauth2.example.test/token",
    }
    account.update(overrides)
    return json.dumps({k: v for k, v in account.items() if v is not None})
