"""Picks the push sender for each platform. A platform without credentials logs reminders in development;
in production it sends nothing (and so records nothing), with a warning at startup naming what is missing."""

import logging

import httpx

from app.core.clock import Clock, system_clock
from app.core.config import Settings
from app.modules.reminders.apns import ApnsSender
from app.modules.reminders.fcm import FcmSender
from app.modules.reminders.push import LogPushSender, PushSender, UnconfiguredPushSender

logger = logging.getLogger("uyren.reminders")
APNS_SETTINGS = ("apns_key_id", "apns_team_id", "apns_key", "apns_topic")


def _fallback(settings: Settings, platform: str, missing: list[str], partial: bool) -> PushSender:
    names = ", ".join(f"UYREN_{name.upper()}" for name in missing)
    if settings.env == "prod":
        logger.warning("%s reminders are not sent: %s not set", platform, names)
        return UnconfiguredPushSender()
    if partial:
        logger.warning("%s push settings are incomplete (%s not set); reminders are logged", platform, names)
    return LogPushSender()


def _apns(settings: Settings, client: httpx.AsyncClient, clock: Clock) -> PushSender:
    missing = [name for name in APNS_SETTINGS if not getattr(settings, name)]
    key = settings.apns_key
    if missing or key is None:
        return _fallback(settings, "iOS", missing, partial=len(missing) < len(APNS_SETTINGS))
    return ApnsSender(
        key_id=str(settings.apns_key_id),
        team_id=str(settings.apns_team_id),
        key=key.get_secret_value(),
        topic=str(settings.apns_topic),
        sandbox=settings.apns_sandbox,
        client=client,
        clock=clock,
    )


def _fcm(settings: Settings, client: httpx.AsyncClient, clock: Clock) -> PushSender:
    if settings.fcm_service_account is None:
        return _fallback(settings, "Android", ["fcm_service_account"], partial=False)
    return FcmSender(settings.fcm_service_account.get_secret_value(), client=client, clock=clock)


def build_push_senders(
    settings: Settings, client: httpx.AsyncClient, clock: Clock = system_clock
) -> dict[str, PushSender]:
    """`client` is shared and owned by the caller, who closes it."""
    return {"ios": _apns(settings, client, clock), "android": _fcm(settings, client, clock)}
