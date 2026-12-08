"""A small unit-economics model for the subscription bot.

Prices come from ``billing``; every other number is an ASSUMPTION to be replaced with your own
measurements (conversion, usage, costs). The point is the structure: what must be true for the
free tier to pay for itself, and how uncertain the answer is.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

import numpy as np
import pandas as pd

from .billing import PLANS


@dataclass(frozen=True)
class Assumptions:
    free_credits: int = 5
    free_usage_rate: float = 0.6            # share of free credits a typical signup actually uses
    cost_per_file: float = 0.002            # variable compute cost per transcription, USD (0 for a free API)
    conversion: float = 0.04                # share of signups who ever buy
    plan_mix: dict = field(default_factory=lambda: {1: 0.55, 3: 0.20, 6: 0.15, 12: 0.10})  # first purchase
    renewal_prob: float = 0.45              # chance a payer buys again when the plan ends
    premium_files_per_month: float = 20.0   # unlimited plan, typical use
    admin_minutes_per_payment: float = 3.0  # manual receipt check + /upgrade
    admin_hourly_value: float = 8.0         # USD, what an hour of your time is worth
    acquisition_cost: float = 0.0           # marketing spend per signup, USD (0 = purely organic)

    def with_(self, **kw) -> "Assumptions":
        return replace(self, **kw)


def mean_plan_months(a: Assumptions) -> float:
    return sum(p * m for m, p in a.plan_mix.items())


def mean_plan_price(a: Assumptions) -> float:
    return sum(p * PLANS[m].usd for m, p in a.plan_mix.items())


def purchases_per_payer(a: Assumptions) -> float:
    """Expected number of purchases when each one is followed by another with probability ``renewal_prob``."""
    return 1.0 / (1.0 - a.renewal_prob)


def net_value_per_payer(a: Assumptions) -> float:
    """Revenue from a paying customer minus the cost of serving and verifying them (USD)."""
    n = purchases_per_payer(a)
    revenue = n * mean_plan_price(a)
    serving = n * mean_plan_months(a) * a.premium_files_per_month * a.cost_per_file
    admin = n * a.admin_minutes_per_payment / 60 * a.admin_hourly_value
    return revenue - serving - admin


def free_cost_per_signup(a: Assumptions) -> float:
    """What the free tier costs per signup, whether or not they ever pay."""
    return a.free_credits * a.free_usage_rate * a.cost_per_file


def value_per_signup(a: Assumptions) -> float:
    """Expected net value of one signup before free-tier and acquisition costs (a lifetime-value estimate)."""
    return a.conversion * net_value_per_payer(a)


def max_acquisition_cost(a: Assumptions) -> float:
    """The most you can pay to acquire a signup and still break even (LTV minus free-tier cost)."""
    return value_per_signup(a) - free_cost_per_signup(a)


def contribution_per_signup(a: Assumptions) -> float:
    return value_per_signup(a) - free_cost_per_signup(a) - a.acquisition_cost


def break_even_conversion(a: Assumptions) -> float:
    """Conversion at which a signup's contribution is exactly zero (before fixed costs)."""
    net = net_value_per_payer(a)
    return float("inf") if net <= 0 else (free_cost_per_signup(a) + a.acquisition_cost) / net


def signups_to_cover_fixed_cost(a: Assumptions, fixed_cost_per_month: float) -> float:
    c = contribution_per_signup(a)
    return float("inf") if c <= 0 else fixed_cost_per_month / c


def simulate_cohort(a: Assumptions, n_signups: int = 1000, n_sims: int = 5000, seed: int = 0,
                    conversion_concentration: float = 60.0, renewal_concentration: float = 30.0) -> pd.DataFrame:
    """Monte Carlo over one cohort of signups, with uncertainty about the true conversion and renewal rates.

    The unknown rates are drawn from Beta distributions centred on the assumptions (the concentration
    is the strength of belief: higher means less uncertainty); buyers and their plan choices are then
    random draws. Returns one row per simulated cohort with revenue, costs and profit in USD.
    """
    rng = np.random.default_rng(seed)
    months = np.array(sorted(a.plan_mix))
    probs = np.array([a.plan_mix[m] for m in months], float)
    probs /= probs.sum()
    prices = np.array([PLANS[m].usd for m in months], float)
    rows = []
    for _ in range(n_sims):
        conv = rng.beta(a.conversion * conversion_concentration, (1 - a.conversion) * conversion_concentration)
        renew = rng.beta(a.renewal_prob * renewal_concentration, (1 - a.renewal_prob) * renewal_concentration)
        payers = rng.binomial(n_signups, conv)
        first = rng.multinomial(payers, probs) if payers else np.zeros(len(months), int)
        # each payer buys 1 + Geometric(1 - renew) - 1 more times; repeat purchases follow the same mix
        extra = rng.geometric(1 - renew, size=payers) - 1 if payers else np.array([], int)
        n_extra = int(extra.sum())
        again = rng.multinomial(n_extra, probs) if n_extra else np.zeros(len(months), int)
        counts = first + again
        revenue = float((counts * prices).sum())
        paid_months = float((counts * months).sum())
        serving = paid_months * a.premium_files_per_month * a.cost_per_file
        free = n_signups * free_cost_per_signup(a)
        acquisition = n_signups * a.acquisition_cost
        admin = int(counts.sum()) * a.admin_minutes_per_payment / 60 * a.admin_hourly_value
        rows.append({"conversion": conv, "renewal": renew, "payers": payers, "revenue": revenue,
                     "serving_cost": serving, "free_tier_cost": free, "acquisition_cost": acquisition,
                     "admin_cost": admin, "profit": revenue - serving - free - acquisition - admin})
    return pd.DataFrame(rows)
