"""Money helpers. Amounts are integer minor units paired with an upper-case ISO-4217 code (LI-6).

Models declare `<name>_minor = models.BigIntegerField()` and `currency = models.CharField(max_length=3)` and add
`money.check_constraints()` to `Meta.constraints`. Floats are rejected everywhere.
"""

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation, localcontext

from django.db import models

from crowdraise.platform.errors import DomainError

# Active ISO-4217 currencies and their minor units (ISO 4217 list one, snapshot 2026). Codes without a minor unit
# (precious metals, bond units, SDR, test and "no currency" codes) are deliberately absent: they cannot be money here.
_ZERO_DECIMAL = "BIF CLP DJF GNF ISK JPY KMF KRW PYG RWF UGX UYI VND VUV XAF XOF XPF"
_THREE_DECIMAL = "BHD IQD JOD KWD LYD OMR TND"
_FOUR_DECIMAL = "CLF UYW"
_TWO_DECIMAL = (
    "AED AFN ALL AMD AOA ARS AUD AWG AZN BAM BBD BDT BGN BMD BND BOB BOV BRL BSD BTN BWP BYN BZD CAD CDF CHE CHF "
    "CHW CNY COP COU CRC CUP CVE CZK DKK DOP DZD EGP ERN ETB EUR FJD FKP GBP GEL GHS GIP GMD GTQ GYD HKD HNL HTG HUF "
    "IDR ILS INR IRR JMD KES KGS KHR KPW KYD KZT LAK LBP LKR LRD LSL MAD MDL MGA MKD MMK MNT MOP MRU MUR MVR MWK MXN "
    "MXV MYR MZN NAD NGN NIO NOK NPR NZD PAB PEN PGK PHP PKR PLN QAR RON RSD RUB SAR SBD SCR SDG SEK SGD SHP SLE SOS "
    "SRD SSP STN SVC SYP SZL THB TJS TMT TOP TRY TTD TWD TZS UAH USD USN UYU UZS VED VES WST XCD XCG YER ZAR ZMW ZWG"
)

CURRENCY_MINOR_UNITS: dict[str, int] = {
    **dict.fromkeys(_TWO_DECIMAL.split(), 2),
    **dict.fromkeys(_ZERO_DECIMAL.split(), 0),
    **dict.fromkeys(_THREE_DECIMAL.split(), 3),
    **dict.fromkeys(_FOUR_DECIMAL.split(), 4),
}

CURRENCY_PATTERN = r"^[A-Z]{3}$"
_CODE_SHAPE = re.compile(r"[A-Za-z]{3}")


def _reject_float(name: str, value: object) -> None:
    if isinstance(value, float):
        raise TypeError(f"{name} must not be a float; use Decimal, str or int.")


def validate_currency(code: str) -> str:
    """Return the upper-case code if it is an active ISO-4217 currency; otherwise raise `invalid_currency` (400)."""
    if isinstance(code, str) and _CODE_SHAPE.fullmatch(code):
        upper = code.upper()
        if upper in CURRENCY_MINOR_UNITS:
            return upper
    raise DomainError("invalid_currency", "Unsupported currency.", 400, {"currency": code})


def minor_units(currency: str) -> int:
    """Number of decimal places of the currency (USD 2, JPY 0, KWD 3)."""
    return CURRENCY_MINOR_UNITS[validate_currency(currency)]


def _invalid_amount(amount: object, currency: str, reason: str) -> DomainError:
    return DomainError("invalid_amount", reason, 400, {"amount": str(amount), "currency": currency})


def to_minor(amount: Decimal | str | int, currency: str) -> int:
    """Convert a decimal amount to integer minor units (`"10.00"` USD → 1000).

    More decimal places than the currency allows (`"10.005"` USD) raise `invalid_amount` (400); the conversion itself
    rounds half up, which with that rule only affects representation noise like `"10.000"`.
    """
    _reject_float("amount", amount)
    code = validate_currency(currency)
    if isinstance(amount, bool) or not isinstance(amount, Decimal | str | int):
        raise TypeError("amount must be a Decimal, str or int.")
    try:
        value = Decimal(amount.strip()) if isinstance(amount, str) else Decimal(amount)
    except InvalidOperation:
        raise _invalid_amount(amount, code, "Amount is not a number.") from None
    if not value.is_finite():
        raise _invalid_amount(amount, code, "Amount is not a number.")
    with localcontext() as ctx:
        ctx.prec = max(28, len(value.as_tuple().digits) + 10)
        scaled = value.scaleb(CURRENCY_MINOR_UNITS[code])
        if scaled != scaled.to_integral_value():
            raise _invalid_amount(amount, code, f"{code} allows at most {CURRENCY_MINOR_UNITS[code]} decimal places.")
        return int(scaled.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def from_minor(amount_minor: int, currency: str) -> Decimal:
    """Convert integer minor units back to a Decimal with the currency's decimal places (1000 USD → 10.00)."""
    _reject_float("amount_minor", amount_minor)
    if isinstance(amount_minor, bool) or not isinstance(amount_minor, int):
        raise TypeError("amount_minor must be an int.")
    places = minor_units(currency)
    with localcontext() as ctx:
        ctx.prec = max(28, len(str(abs(amount_minor))) + 10)
        return Decimal(amount_minor).scaleb(-places).quantize(Decimal(1).scaleb(-places))


def format(amount_minor: int, currency: str) -> str:  # noqa: A001 - name fixed by the spec (money.format)
    """`"USD 1,234.56"`: code, space, grouped amount with the currency's decimals; negative as `"-USD 0.05"`."""
    code = validate_currency(currency)
    value = from_minor(amount_minor, code)
    sign = "-" if value < 0 else ""
    places = CURRENCY_MINOR_UNITS[code]
    return f"{sign}{code} {abs(value):,.{places}f}"


def percent_of(amount_minor: int, pct: Decimal | int) -> int:
    """`amount_minor * pct / 100`, rounded half up to an integer minor amount (1% of 10,000,000 → 100,000)."""
    _reject_float("amount_minor", amount_minor)
    _reject_float("pct", pct)
    if isinstance(amount_minor, bool) or not isinstance(amount_minor, int):
        raise TypeError("amount_minor must be an int.")
    if isinstance(pct, bool) or not isinstance(pct, Decimal | int):
        raise TypeError("pct must be a Decimal or int.")
    pct_value = Decimal(pct)
    with localcontext() as ctx:
        ctx.prec = len(str(abs(amount_minor))) + len(pct_value.as_tuple().digits) + 10
        result = Decimal(amount_minor) * pct_value / Decimal(100)
        return int(result.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def check_constraints(prefix: str = "") -> list[models.BaseConstraint]:
    """DB constraints for a money pair: `<prefix>currency` must look like an ISO-4217 code.

    Use in `Meta.constraints`, e.g. `constraints = [*money.check_constraints()]`, or with a prefix for a second pair
    (`check_constraints("fee_")` checks `fee_currency`). Constraint names are unique per model.
    """
    field = f"{prefix}currency"
    return [
        models.CheckConstraint(
            condition=models.Q(**{f"{field}__regex": CURRENCY_PATTERN}),
            name=f"%(app_label)s_%(class)s_{field}_iso4217",
        )
    ]
