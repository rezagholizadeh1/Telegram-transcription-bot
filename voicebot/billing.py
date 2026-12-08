"""Plans and prices.

One base monthly price per currency, a flat discount for longer commitments, and rounding rules
chosen so the published price list is reproduced exactly:

    USD   1 / 3 / 6 / 12 months  ->  5 / 14 / 28 / 56
    Toman 1 / 3 / 6 / 12 months  ->  250,000 / 700,000 / 1,400,000 / 2,800,000
"""
from __future__ import annotations

from dataclasses import dataclass

BASE_USD = 5
BASE_TOMAN = 250_000
MULTI_MONTH_DISCOUNT = 0.06
PLAN_MONTHS = (1, 3, 6, 12)
_FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def _round_to(value: float, step: int) -> int:
    return int(round(value / step) * step)


@dataclass(frozen=True)
class Plan:
    months: int
    usd: int
    toman: int
    discount: float

    @property
    def usd_per_month(self) -> float:
        return self.usd / self.months

    @property
    def effective_discount(self) -> float:
        """Real saving versus buying month by month, after rounding."""
        return 1 - self.usd / (BASE_USD * self.months)


def make_plan(months: int, base_usd: float = BASE_USD, base_toman: float = BASE_TOMAN,
              discount: float = MULTI_MONTH_DISCOUNT) -> Plan:
    if months < 1:
        raise ValueError("months must be at least 1")
    d = discount if months > 1 else 0.0
    return Plan(months, _round_to(base_usd * months * (1 - d), 1),
                _round_to(base_toman * months * (1 - d), 50_000), d)


PLANS = {m: make_plan(m) for m in PLAN_MONTHS}


def persian_digits(text: str) -> str:
    return text.translate(_FA_DIGITS)


def plan_label(lang: str, months: int) -> str:
    """Button text such as '3 Months - $14 (6% off)'."""
    p = PLANS[months]
    off = round(p.discount * 100)
    if lang == "fa":
        unit = "۱ سال" if months == 12 else persian_digits(f"{months} ماه")
        label = f"{unit} - {persian_digits(f'{p.toman:,}')} تومان"
        return label + (f" ({persian_digits(str(off))}٪ تخفیف)" if off else "")
    unit = "1 Year" if months == 12 else f"{months} Month" + ("s" if months > 1 else "")
    return f"{unit} - ${p.usd}" + (f" ({off}% off)" if off else "")
