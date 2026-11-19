"""SMS pumping and code guessing guards (docs/hardening-v1.md, H4 and the review that followed)."""

import asyncio

import pytest

from app.core.errors import AppError
from app.modules.identity.otp import SMS_GLOBAL_KEY, OtpService

PHONE = "+77011234567"


def service(settings, redis, sender, **limits) -> OtpService:
    return OtpService(redis=redis, settings=settings.model_copy(update=limits), sender=sender)


async def refused(call) -> AppError:
    with pytest.raises(AppError) as err:
        await call
    return err.value


async def counter(redis, key) -> int:
    return int(await redis.get(key) or 0)


def other_than(code: str) -> str:
    return "000000" if code != "000000" else "111111"


async def test_an_address_over_its_limit_never_uses_up_the_phones_quota(settings, redis, sender):
    otp = service(settings, redis, sender, otp_per_ip_per_hour=1)
    await otp.request("+77010000001", purpose="login", ip="9.9.9.9")

    error = await refused(otp.request(PHONE, purpose="login", ip="9.9.9.9"))

    assert error.code == "rate_limited"
    assert await counter(redis, f"otp:rate:login:phone:{PHONE}") == 0
    assert await redis.get(f"otp:cooldown:login:{PHONE}") is None  # may try again from elsewhere at once
    assert len(sender.sent) == 1


async def test_a_double_tap_inside_the_cooldown_counts_once(settings, redis, sender):
    otp = service(settings, redis, sender)
    await otp.request(PHONE, purpose="login", ip="9.9.9.9")

    assert (await refused(otp.request(PHONE, purpose="login", ip="9.9.9.9"))).code == "otp_cooldown"
    assert await counter(redis, "otp:rate:ip:9.9.9.9") == 1
    assert await counter(redis, f"otp:rate:login:phone:{PHONE}") == 1
    assert await counter(redis, SMS_GLOBAL_KEY) == 1


async def test_a_failed_send_gives_every_counter_back(settings, redis):
    class Down:
        async def send(self, phone, code, purpose):
            raise ConnectionError("gateway down")

    otp = service(settings, redis, Down())

    assert (await refused(otp.request(PHONE, purpose="login", ip="9.9.9.9"))).code == "otp_send_failed"
    for key in ("otp:rate:ip:9.9.9.9", "otp:rate:net:9.9.9.0/24", f"otp:rate:login:phone:{PHONE}"):
        assert await counter(redis, key) == 0
    assert await counter(redis, SMS_GLOBAL_KEY) == 0
    assert await redis.get(f"otp:cooldown:login:{PHONE}") is None


async def test_a_whole_slash_24_shares_one_budget(settings, redis, sender):
    otp = service(settings, redis, sender, otp_per_net_per_hour=2)
    await otp.request("+77010000001", purpose="login", ip="5.6.7.1")
    await otp.request("+77010000002", purpose="login", ip="5.6.7.2")

    error = await refused(otp.request("+77010000003", purpose="login", ip="5.6.7.3"))
    other_net = await otp.request("+77010000004", purpose="login", ip="5.6.8.1")

    assert error.code == "rate_limited" and other_net["expires_in_s"] == settings.otp_ttl_s


async def test_the_breaker_trips_before_anything_is_counted_and_keeps_a_reserve_for_known_numbers(
    settings, redis, sender
):
    otp = service(settings, redis, sender, sms_per_hour_global=5, sms_reserved_for_known_share=0.4)
    for n in range(3):  # 5 × (1 − 0.4) = 3 for new numbers
        await otp.request(f"+7701000000{n}", purpose="login", ip=f"{n + 1}.0.0.1")

    stranger = await refused(otp.request(PHONE, purpose="login", ip="7.0.0.1"))
    returning = await otp.request("+77017654321", purpose="login", ip="7.0.0.1", known_phone=True)

    assert (stranger.code, stranger.status_code) == ("sms_unavailable", 503)
    assert 0 < stranger.retry_after_s <= 3600
    assert returning["expires_in_s"] == settings.otp_ttl_s
    assert await redis.get(f"otp:cooldown:login:{PHONE}") is None
    assert await counter(redis, f"otp:rate:login:phone:{PHONE}") == 0
    assert await counter(redis, "otp:rate:ip:7.0.0.1") == 1  # only the returning learner's code


async def test_the_breaker_stops_known_numbers_at_the_full_budget(settings, redis, sender):
    otp = service(settings, redis, sender, sms_per_hour_global=1)
    await otp.request("+77010000001", purpose="login", ip="1.0.0.1", known_phone=True)

    error = await refused(otp.request(PHONE, purpose="login", ip="2.0.0.1", known_phone=True))

    assert error.code == "sms_unavailable" and len(sender.sent) == 1


async def test_parallel_requests_never_send_past_the_budget(settings, redis, sender):
    otp = service(settings, redis, sender, sms_per_hour_global=2, sms_reserved_for_known_share=0)

    results = await asyncio.gather(
        *(otp.request(f"+7701000000{n}", purpose="login", ip=f"{n + 1}.0.0.1") for n in range(4)),
        return_exceptions=True,
    )

    assert len(sender.sent) == 2
    assert sorted(r.code for r in results if isinstance(r, AppError)) == ["sms_unavailable"] * 2
    assert await counter(redis, SMS_GLOBAL_KEY) == 2


async def test_wrong_codes_lock_the_phone_only_from_that_network(settings, redis, sender):
    otp = service(settings, redis, sender, otp_failures_per_phone=3, otp_max_attempts=100)
    await otp.request(PHONE, purpose="login", ip="1.1.1.1")
    code = sender.last_code(PHONE)
    for _ in range(3):
        error = await refused(otp.verify(PHONE, other_than(code), purpose="login", ip="6.6.6.6"))
        assert error.code == "otp_invalid"

    attacker = await refused(otp.verify(PHONE, code, purpose="login", ip="6.6.6.7"))
    await otp.verify(PHONE, code, purpose="login", ip="1.1.1.1")  # the learner's own network still works

    assert (attacker.code, attacker.status_code) == ("otp_locked", 423)
    assert 0 < attacker.retry_after_s <= settings.otp_failure_lock_s


async def test_a_code_still_dies_after_its_own_five_attempts(settings, redis, sender):
    otp = service(settings, redis, sender)
    await otp.request(PHONE, purpose="login", ip="1.1.1.1")
    code = sender.last_code(PHONE)

    codes = [
        (await refused(otp.verify(PHONE, other_than(code), purpose="login", ip=f"{n}.0.0.1"))).code
        for n in range(1, 6)
    ]

    assert codes[-1] == "otp_locked"
    assert (await refused(otp.verify(PHONE, code, purpose="login", ip="1.1.1.1"))).code == "otp_expired"


async def test_wrong_codes_while_a_code_is_absent_do_not_count(settings, redis, sender):
    otp = service(settings, redis, sender, otp_failures_per_phone=1)

    assert (await refused(otp.verify(PHONE, "123456", purpose="login"))).code == "otp_expired"
    await otp.request(PHONE, purpose="login", ip="1.1.1.1")
    await otp.verify(PHONE, sender.last_code(PHONE), purpose="login")


async def test_otp_verify_is_limited_per_address(app, client, sender):
    app.state.settings = app.state.settings.model_copy(update={"otp_verify_per_ip_per_hour": 2})
    body = {"phone": PHONE, "code": "123456"}

    statuses = [(await client.post("/v1/auth/otp/verify", json=body)).status_code for _ in range(3)]

    assert statuses == [400, 400, 429]


async def test_a_new_account_refusal_does_not_use_up_the_code(app, client, sender):
    app.state.settings = app.state.settings.model_copy(update={"new_accounts_per_ip_per_day": 0})
    await client.post("/v1/auth/otp/request", json={"phone": PHONE})
    code = sender.last_code(PHONE)

    refused_once = await client.post("/v1/auth/otp/verify", json={"phone": PHONE, "code": code})
    app.state.settings = app.state.settings.model_copy(update={"new_accounts_per_ip_per_day": 1})
    accepted = await client.post("/v1/auth/otp/verify", json={"phone": PHONE, "code": code})

    assert refused_once.status_code == 429
    assert accepted.status_code == 200 and accepted.json()["data"]["user"]["is_new"] is True


async def test_only_created_accounts_count_toward_the_daily_limit(app, client, sender):
    app.state.settings = app.state.settings.model_copy(update={"new_accounts_per_ip_per_day": 1})
    await client.post("/v1/auth/otp/request", json={"phone": PHONE})
    wrong = await client.post("/v1/auth/otp/verify", json={"phone": PHONE, "code": "000000"})
    right = await client.post("/v1/auth/otp/verify", json={"phone": PHONE, "code": sender.last_code(PHONE)})

    assert wrong.status_code == 400 and right.status_code == 200  # the failed try did not use the slot
