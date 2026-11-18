"""Phone number parsing: everything is stored and compared in E.164 form."""

import phonenumbers

from app.core.errors import AppError


def _invalid() -> AppError:
    return AppError("invalid_phone", "Enter a Kazakhstan mobile number, for example +7 701 123 45 67", 422)


def normalize_phone(raw: str, allowed_regions: tuple[str, ...]) -> str:
    candidate = raw.strip()
    if candidate.startswith("8") and len("".join(ch for ch in candidate if ch.isdigit())) == 11:
        candidate = "+7" + "".join(ch for ch in candidate if ch.isdigit())[1:]
    try:
        parsed = phonenumbers.parse(candidate, allowed_regions[0] if allowed_regions else None)
    except phonenumbers.NumberParseException as exc:
        raise _invalid() from exc
    if not phonenumbers.is_valid_number(parsed):
        raise _invalid()
    if phonenumbers.region_code_for_number(parsed) not in allowed_regions:
        raise _invalid()
    if phonenumbers.number_type(parsed) not in (
        phonenumbers.PhoneNumberType.MOBILE,
        phonenumbers.PhoneNumberType.FIXED_LINE_OR_MOBILE,
    ):
        raise _invalid()
    return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)
