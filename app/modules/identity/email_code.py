"""A keyed one-way code of an email address (docs/remote-config-v1.md, "The VIP list").

We recognise the addresses on the VIP list without keeping any address: sign-in stores this code, and the list
is turned into the same codes. The key comes from `UYREN_JWT_SECRET`, so a copy of the database alone does not
let anyone test addresses against it. A new secret makes old codes useless until each learner signs in again.
"""

import hashlib
import hmac
import re

_GMAIL = ("gmail.com", "googlemail.com")
_ADDRESS = re.compile(r"[^\s@,;]{1,64}@[^\s@,;]{1,190}\.[^\s@,;.]{2,63}")
_PURPOSE = b"uyren:email-code:v1"


def is_gmail(email: str) -> bool:
    return email.strip().lower().rpartition("@")[2] in _GMAIL


def _normal(email: str) -> str:
    """Gmail ignores case, dots and anything after "+", so `Ali.Bek+x@gmail.com` is `alibek@gmail.com`."""
    address = email.strip().lower()
    if not _ADDRESS.fullmatch(address):
        raise ValueError("not an email address")
    name, _, domain = address.rpartition("@")
    if domain not in _GMAIL:
        return address
    name = name.partition("+")[0].replace(".", "")
    if not name:
        raise ValueError("not an email address")
    return f"{name}@gmail.com"


def email_code(secret: str, email: str) -> str:
    """ValueError when `email` is not an address."""
    key = hmac.digest(secret.encode(), _PURPOSE, hashlib.sha256)
    return hmac.new(key, _normal(email).encode(), hashlib.sha256).hexdigest()
