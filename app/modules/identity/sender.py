"""Where one-time codes are delivered. Week 1 has only a log sender for local development."""

import logging
from typing import Protocol

logger = logging.getLogger("uyren.otp")


class OtpSender(Protocol):
    async def send(self, phone: str, code: str, purpose: str) -> None: ...


class LogOtpSender:
    """Prints the code to the server log. Refused at startup when UYREN_ENV=prod."""

    async def send(self, phone: str, code: str, purpose: str) -> None:
        logger.warning("DEV OTP for %s (%s): %s", phone, purpose, code)
