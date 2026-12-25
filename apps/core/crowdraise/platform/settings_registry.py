"""Every platform setting: type, default, validation and whether `GET /api/v1/config` shows it (PLAT-F20).

Values are stored as JSON. Decimals are stored as strings (no float drift); `to_python` turns them into `Decimal`.
"""

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from crowdraise.platform import money

Normalize = Callable[[Any], Any]
ToPython = Callable[[Any], Any]


class InvalidValue(ValueError):
    """The value is not acceptable for this key; the message is shown to the caller."""


def _identity(stored: Any) -> Any:
    return stored


@dataclass(frozen=True)
class SettingDef:
    key: str
    value_type: str
    default: Any
    normalize: Normalize  # raises InvalidValue; returns the JSON value to store
    public: bool = False
    to_python: ToPython = _identity


def _bool(value: Any) -> bool:
    if not isinstance(value, bool):
        raise InvalidValue("Must be true or false.")
    return value


def _int(low: int, high: int) -> Normalize:
    def check(value: Any) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise InvalidValue("Must be a whole number.")
        if not low <= value <= high:
            raise InvalidValue(f"Must be between {low} and {high}.")
        return value

    return check


def _enum(*choices: str) -> Normalize:
    def check(value: Any) -> str:
        if value not in choices:
            raise InvalidValue(f"Must be one of: {', '.join(choices)}.")
        return str(value)

    return check


def _to_decimal(value: Any) -> Decimal:
    if isinstance(value, bool) or isinstance(value, float) or not isinstance(value, str | int | Decimal):
        raise InvalidValue('Must be a decimal number given as a string, such as "1.00".')
    try:
        number = Decimal(str(value).strip())
    except InvalidOperation:
        raise InvalidValue("Must be a decimal number.") from None
    if not number.is_finite():
        raise InvalidValue("Must be a finite decimal number.")
    return number


def _decimal(low: str, high: str, places: int | None) -> Normalize:
    def check(value: Any) -> str:
        number = _to_decimal(value)
        if not Decimal(low) <= number <= Decimal(high):
            raise InvalidValue(f"Must be between {low} and {high}.")
        if places is not None:
            if number.as_tuple().exponent < -places:  # type: ignore[operator]
                raise InvalidValue(f"At most {places} decimal places.")
            number = number.quantize(Decimal(1).scaleb(-places))
        return format(number, "f")

    return check


def _string(max_length: int) -> Normalize:
    def check(value: Any) -> str:
        if not isinstance(value, str):
            raise InvalidValue("Must be text.")
        text = value.strip()
        if len(text) > max_length:
            raise InvalidValue(f"At most {max_length} characters.")
        return text

    return check


def _money_or_null(value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {"amount_minor", "currency"}:
        raise InvalidValue('Must be null or {"amount_minor": <whole number>, "currency": "<ISO code>"}.')
    amount = value["amount_minor"]
    if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
        raise InvalidValue("amount_minor must be a whole number above 0.")
    try:
        currency = money.validate_currency(value["currency"])
    except Exception:
        raise InvalidValue("currency must be an active ISO-4217 code.") from None
    return {"amount_minor": amount, "currency": currency}


def _dual_approval(value: Any) -> dict[str, int]:
    if not isinstance(value, dict) or not value:
        raise InvalidValue('Must map currency codes to amounts, such as {"USD": 100000}.')
    result: dict[str, int] = {}
    for code, amount in value.items():
        try:
            currency = money.validate_currency(code)
        except Exception:
            raise InvalidValue(f"{code!r} is not an active ISO-4217 code.") from None
        if isinstance(amount, bool) or not isinstance(amount, int) or amount < 0:
            raise InvalidValue("Amounts must be whole numbers, 0 or more.")
        result[currency] = amount
    return result


QUALITY_KEYS = ("weighted", "min_dimension", "grounding")


def _quality_thresholds(value: Any) -> dict[str, str]:
    if not isinstance(value, dict) or set(value) != set(QUALITY_KEYS):
        raise InvalidValue(f"Must have exactly these keys: {', '.join(QUALITY_KEYS)}.")
    check = _decimal("1.0", "5.0", None)
    return {name: check(value[name]) for name in QUALITY_KEYS}


def _decimals(stored: Any) -> Decimal:
    return Decimal(stored)


def _decimal_map(stored: dict[str, str]) -> dict[str, Decimal]:
    return {name: Decimal(number) for name, number in stored.items()}


def _def(key: str, value_type: str, default: Any, normalize: Normalize, *, public: bool = False, **extra: Any) -> None:
    REGISTRY[key] = SettingDef(key, value_type, default, normalize, public, **extra)


REGISTRY: dict[str, SettingDef] = {}
_def("HELD_PAYMENTS_ENABLED", "bool", False, _bool, public=True)
_def("LEGAL_DRAFTING_MODE", "enum", "template_only", _enum("template_only", "full"), public=True)
_def("CHARGING_ENABLED", "bool", False, _bool, public=True)
_def("AI_MONTHLY_BUDGET", "money", None, _money_or_null)
_def("UPGRADE_TIER_ENABLED", "bool", False, _bool, public=True)
_def("platform_fee_investor_pct", "decimal", "1.00", _decimal("0.00", "10.00", 2), public=True, to_python=_decimals)
_def("platform_fee_founder_pct", "decimal", "1.00", _decimal("0.00", "10.00", 2), public=True, to_python=_decimals)
_def("kyc_confidence_threshold", "decimal", "0.85", _decimal("0.50", "1.00", 2), to_python=_decimals)
_def("KYC_AI_ZERO_RETENTION_AGREEMENT", "bool", False, _bool)
_def("KYC_IMAGE_RETENTION_DAYS_AFTER_CLOSURE", "int", 90, _int(1, 3650))
_def("accreditation_valid_days", "int", 90, _int(1, 365), public=True)
_def("payout_change_hold_hours", "int", 72, _int(0, 720), public=True)
_def("dual_approval_amount_minor", "object", {"USD": 100000}, _dual_approval)
_def("dispute_window_days", "int", 14, _int(1, 90), public=True)
_def("dispute_response_days", "int", 3, _int(1, 30), public=True)
_def("dispute_decision_days", "int", 7, _int(1, 60), public=True)
_def(
    "quality_thresholds",
    "object",
    {"weighted": "3.5", "min_dimension": "3", "grounding": "4"},
    _quality_thresholds,
    to_python=_decimal_map,
)
_def("stripe_approval_ref", "string", "", _string(500))
_def("counsel_opinion_ref", "string", "", _string(500))

GATE_KEYS = ("stripe_approval_ref", "counsel_opinion_ref")
