"""The log sender, push settings and the per-platform sender factory (docs/reminders-v1.md)."""

import logging

import httpx

from app.core.config import Settings
from app.core.logs import quiet_http_logs
from app.modules.reminders.apns import ApnsSender
from app.modules.reminders.factory import build_push_senders
from app.modules.reminders.fcm import FcmSender
from app.modules.reminders.push import LogPushSender, PushMessage, PushResult, UnconfiguredPushSender
from tests.reminders.keys import p8_pem, service_account

MESSAGE = PushMessage(title="Uyren", body="Сәлем", data={"kind": "daily", "route": "/home/today"})
APNS = {
    "apns_key_id": "KEY123",
    "apns_team_id": "TEAM456",
    "apns_key": p8_pem(),
    "apns_topic": "kz.uyren.app",
}


def settings(**values) -> Settings:
    return Settings(_env_file=None, env="test", **values)


async def test_the_log_sender_writes_the_reminder_without_the_full_token(caplog):
    with caplog.at_level(logging.INFO, logger="uyren.reminders"):
        result = await LogPushSender().send("0123456789abcdef-secret-tail", MESSAGE)

    assert result is PushResult.SENT
    assert "Сәлем" in caplog.text and "01234567" in caplog.text and "secret-tail" not in caplog.text


def test_with_nothing_configured_both_platforms_log():
    senders = build_push_senders(settings(), httpx.AsyncClient())

    assert isinstance(senders["ios"], LogPushSender) and isinstance(senders["android"], LogPushSender)


def test_apns_is_used_for_ios_when_fully_configured():
    senders = build_push_senders(settings(**APNS, apns_sandbox=True), httpx.AsyncClient())

    assert isinstance(senders["ios"], ApnsSender) and isinstance(senders["android"], LogPushSender)


def test_partial_apns_settings_fall_back_to_log():
    partial = {k: v for k, v in APNS.items() if k != "apns_topic"}

    senders = build_push_senders(settings(**partial), httpx.AsyncClient())

    assert isinstance(senders["ios"], LogPushSender)


def test_fcm_is_used_for_android_when_configured():
    senders = build_push_senders(settings(fcm_service_account=service_account()), httpx.AsyncClient())

    assert isinstance(senders["android"], FcmSender) and isinstance(senders["ios"], LogPushSender)


def test_push_secrets_are_hidden_and_empty_values_are_unset():
    configured = settings(**APNS, fcm_service_account=service_account())
    empty = settings(apns_key="  ", fcm_service_account="", apns_key_id="")

    assert "PRIVATE KEY" not in repr(configured)
    assert empty.apns_key is None and empty.fcm_service_account is None and empty.apns_key_id is None
    assert configured.apns_sandbox is False


PROD = {"env": "prod", "jwt_secret": "j" * 40, "otp_pepper": "p" * 40}


def prod_settings(**values) -> Settings:
    return Settings(_env_file=None, **PROD, **values)


async def test_in_prod_a_platform_without_credentials_never_counts_as_delivered(caplog):
    with caplog.at_level(logging.WARNING, logger="uyren.reminders"):
        senders = build_push_senders(prod_settings(), httpx.AsyncClient())

    assert isinstance(senders["ios"], UnconfiguredPushSender)
    assert isinstance(senders["android"], UnconfiguredPushSender)
    assert await senders["ios"].send("abc", MESSAGE) is PushResult.FAILED
    assert "iOS reminders are not sent" in caplog.text and "Android reminders are not sent" in caplog.text


async def test_incomplete_apns_settings_are_named_in_a_warning(caplog):
    partial = {k: v for k, v in APNS.items() if k != "apns_topic"}

    with caplog.at_level(logging.WARNING, logger="uyren.reminders"):
        senders = build_push_senders(
            prod_settings(**partial, fcm_service_account=service_account()), httpx.AsyncClient()
        )

    assert isinstance(senders["ios"], UnconfiguredPushSender) and isinstance(senders["android"], FcmSender)
    assert "UYREN_APNS_TOPIC" in caplog.text


def test_http_client_logs_never_show_device_tokens(app):
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.NOTSET)

    quiet_http_logs()

    assert logging.getLogger("httpx").level == logging.getLogger("httpcore").level == logging.WARNING


def test_the_api_and_the_worker_quiet_http_client_logs(tmp_path, settings):
    import os
    import subprocess
    import sys
    from pathlib import Path

    from app.main import create_app

    logging.getLogger("httpx").setLevel(logging.NOTSET)
    create_app(settings)
    assert logging.getLogger("httpx").level == logging.WARNING

    root = Path(__file__).resolve().parents[2]
    env = {k: v for k, v in os.environ.items() if not k.startswith("UYREN_")} | {"PYTHONPATH": str(root)}
    code = "import logging, app.worker; print(logging.getLogger('httpx').level)"
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code], cwd=tmp_path, env=env, capture_output=True, text=True, check=False
    )
    assert result.stdout.strip() == str(logging.WARNING), result.stderr[-500:]
