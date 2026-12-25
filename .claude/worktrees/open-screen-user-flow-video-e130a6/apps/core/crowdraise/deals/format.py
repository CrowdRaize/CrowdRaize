"""Display formatting for deal values (NEGO-F11)."""

from decimal import ROUND_HALF_UP, Decimal

from crowdraise.platform import money

SYMBOLS = {"USD": "$"}


def format_money(minor: int, currency: str = "USD") -> str:
    """`$1,250,000.00` for USD (exact Decimal math); other currencies use `CODE 1,250,000.00`."""
    value = money.from_minor(int(minor), currency)
    places = money.minor_units(currency)
    sign = "-" if value < 0 else ""
    symbol = SYMBOLS.get(currency)
    amount = f"{abs(value):,.{places}f}"
    return f"{sign}{symbol}{amount}" if symbol else f"{sign}{currency} {amount}"


def format_pct(value: object) -> str:
    return f"{Decimal(str(value)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):.2f}%"


def format_multiple(value: object) -> str:
    return f"{Decimal(str(value)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):.2f}x"


def round_half_up(numerator: int, denominator: int) -> int:
    """`numerator / denominator` rounded half up to an integer percentage point (0 when the denominator is 0)."""
    if denominator == 0:
        return 0
    return int((Decimal(numerator * 100) / Decimal(denominator)).quantize(Decimal(1), rounding=ROUND_HALF_UP))
