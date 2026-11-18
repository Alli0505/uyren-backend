import pytest

from app.core.errors import AppError
from app.modules.identity.otp import OtpService

PHONE = "+77011234567"


@pytest.fixture
def otp(settings, redis, sender):
    return OtpService(redis=redis, settings=settings, sender=sender)


async def test_request_sends_six_digit_code_and_reports_timers(otp, sender):
    result = await otp.request(PHONE, purpose="login", ip="1.1.1.1")

    assert result == {"expires_in_s": 300, "resend_after_s": 60}
    code = sender.last_code(PHONE)
    assert len(code) == 6 and code.isdigit()


async def test_code_is_not_stored_in_plain_text(otp, sender, redis):
    await otp.request(PHONE, purpose="login", ip="1.1.1.1")

    stored = await redis.hgetall(f"otp:login:{PHONE}")
    assert sender.last_code(PHONE) not in stored.values()


async def test_correct_code_verifies_once(otp, sender):
    await otp.request(PHONE, purpose="login", ip="1.1.1.1")
    code = sender.last_code(PHONE)

    await otp.verify(PHONE, code, purpose="login")

    with pytest.raises(AppError) as err:
        await otp.verify(PHONE, code, purpose="login")
    assert err.value.code == "otp_expired"


async def test_codes_do_not_cross_purposes(otp, sender):
    await otp.request(PHONE, purpose="login", ip="1.1.1.1")

    with pytest.raises(AppError) as err:
        await otp.verify(PHONE, sender.last_code(PHONE), purpose="guardian")
    assert err.value.code == "otp_expired"


async def test_wrong_code_is_rejected_then_locks_after_max_attempts(otp, settings):
    await otp.request(PHONE, purpose="login", ip="1.1.1.1")

    for _ in range(settings.otp_max_attempts - 1):
        with pytest.raises(AppError) as err:
            await otp.verify(PHONE, "000000", purpose="login")
        assert err.value.code == "otp_invalid"

    with pytest.raises(AppError) as err:
        await otp.verify(PHONE, "000000", purpose="login")
    assert err.value.code == "otp_locked"
    assert err.value.status_code == 423


async def test_resend_inside_cooldown_is_refused_with_retry_after(otp):
    await otp.request(PHONE, purpose="login", ip="1.1.1.1")

    with pytest.raises(AppError) as err:
        await otp.request(PHONE, purpose="login", ip="1.1.1.1")

    assert err.value.code == "otp_cooldown"
    assert 0 < err.value.retry_after_s <= 60


async def test_phone_hourly_limit(otp, settings, redis):
    for _ in range(settings.otp_per_phone_per_hour):
        await otp.request(PHONE, purpose="login", ip="1.1.1.1")
        await redis.delete(f"otp:cooldown:login:{PHONE}")

    with pytest.raises(AppError) as err:
        await otp.request(PHONE, purpose="login", ip="1.1.1.1")
    assert err.value.code == "rate_limited"
    assert err.value.status_code == 429


async def test_ip_hourly_limit_across_phones(otp, settings):
    for i in range(settings.otp_per_ip_per_hour):
        await otp.request(f"+7701123{i:04d}", purpose="login", ip="9.9.9.9")

    with pytest.raises(AppError) as err:
        await otp.request("+77019999999", purpose="login", ip="9.9.9.9")
    assert err.value.code == "rate_limited"


async def test_parallel_wrong_guesses_cannot_exceed_the_attempt_limit(otp, settings):
    import asyncio

    await otp.request(PHONE, purpose="login", ip="1.1.1.1")

    results = await asyncio.gather(
        *(otp.verify(PHONE, f"{i:06d}", purpose="login") for i in range(1, 60)), return_exceptions=True
    )

    codes = [r.code for r in results if isinstance(r, AppError)]
    assert codes.count("otp_invalid") == settings.otp_max_attempts - 1
    assert codes.count("otp_locked") == 1


async def test_a_correct_code_succeeds_only_once_in_parallel(otp, sender):
    import asyncio

    await otp.request(PHONE, purpose="login", ip="1.1.1.1")
    code = sender.last_code(PHONE)

    results = await asyncio.gather(
        *(otp.verify(PHONE, code, purpose="login") for _ in range(5)), return_exceptions=True
    )

    assert sum(r is None for r in results) == 1


async def test_rate_counter_without_ttl_heals_itself(otp, redis):
    await redis.set(f"otp:rate:login:phone:{PHONE}", 1)

    await otp.request(PHONE, purpose="login", ip="1.1.1.1")

    assert await redis.ttl(f"otp:rate:login:phone:{PHONE}") > 0


async def test_parent_codes_do_not_use_the_login_quota(otp, settings, redis):
    for i in range(settings.otp_per_phone_per_hour):
        await otp.request(PHONE, purpose=f"guardian:learner-{i}", ip=f"2.2.2.{i}")

    result = await otp.request(PHONE, purpose="login", ip="3.3.3.3")

    assert result["expires_in_s"] == settings.otp_ttl_s


class BrokenSender:
    async def send(self, phone: str, code: str, purpose: str) -> None:
        raise ConnectionError("SMS gateway down")


async def test_failed_send_frees_the_cooldown_and_reports_503(settings, redis):
    otp = OtpService(redis=redis, settings=settings, sender=BrokenSender())

    with pytest.raises(AppError) as err:
        await otp.request(PHONE, purpose="login", ip="1.1.1.1")

    assert err.value.code == "otp_send_failed"
    assert err.value.status_code == 503
    assert await redis.exists(f"otp:cooldown:login:{PHONE}", f"otp:login:{PHONE}") == 0
