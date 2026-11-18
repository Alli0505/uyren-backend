import pytest

from app.core.errors import AppError
from app.modules.identity.phone import normalize_phone

KZ = ("KZ",)


@pytest.mark.parametrize(
    "raw",
    ["+77011234567", "+7 701 123 45 67", "8 701 123-45-67", "+7 (701) 123 45 67", "77011234567"],
)
def test_normalizes_kazakh_mobile_numbers_to_e164(raw):
    assert normalize_phone(raw, KZ) == "+77011234567"


@pytest.mark.parametrize("raw", ["+79161234567", "+4915112345678", "12345", "", "not a phone", "+7701"])
def test_rejects_non_kazakh_or_invalid_numbers(raw):
    with pytest.raises(AppError) as err:
        normalize_phone(raw, KZ)

    assert err.value.code == "invalid_phone"
    assert err.value.status_code == 422
