"""Reading an Apple .p8 private key from a setting."""

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ec import SECP256R1, EllipticCurvePrivateKey


def load_ec_key(pem: str, setting: str) -> EllipticCurvePrivateKey:
    """The .p8 key as given in the environment; escaped newlines (`\\n`) are accepted.
    `setting` names the key in errors."""
    text = pem.replace("\\n", "\n").strip()
    try:
        key = serialization.load_pem_private_key(text.encode(), password=None)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"The {setting} is not a PEM private key") from exc
    if not isinstance(key, EllipticCurvePrivateKey) or not isinstance(key.curve, SECP256R1):
        raise ValueError(f"The {setting} must be an EC (P-256) private key")
    return key
