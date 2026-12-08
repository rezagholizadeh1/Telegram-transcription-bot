import math

import pytest

from voicebot.economics import (Assumptions, break_even_conversion, max_acquisition_cost, value_per_signup, contribution_per_signup, free_cost_per_signup,
                                mean_plan_months, mean_plan_price, net_value_per_payer, purchases_per_payer,
                                signups_to_cover_fixed_cost, simulate_cohort)


def test_basic_quantities():
    a = Assumptions(plan_mix={1: 0.5, 12: 0.5}, renewal_prob=0.5)
    assert mean_plan_months(a) == pytest.approx(6.5)
    assert mean_plan_price(a) == pytest.approx(0.5 * 5 + 0.5 * 56)
    assert purchases_per_payer(a) == pytest.approx(2.0)
    assert free_cost_per_signup(Assumptions(free_credits=5, free_usage_rate=0.6, cost_per_file=0.01)) == pytest.approx(0.03)


def test_break_even_conversion_gives_zero_contribution():
    a = Assumptions()
    be = break_even_conversion(a)
    assert 0 < be < 1
    assert contribution_per_signup(a.with_(conversion=be)) == pytest.approx(0, abs=1e-12)
    assert contribution_per_signup(a.with_(conversion=be * 1.5)) > 0 > contribution_per_signup(a.with_(conversion=be * 0.5))


def test_free_api_has_zero_break_even_and_costly_files_raise_it():
    assert break_even_conversion(Assumptions(cost_per_file=0.0, admin_minutes_per_payment=0)) == 0
    assert break_even_conversion(Assumptions(cost_per_file=0.02)) > break_even_conversion(Assumptions(cost_per_file=0.002))


def test_more_free_credits_cost_more():
    assert break_even_conversion(Assumptions(free_credits=10)) > break_even_conversion(Assumptions(free_credits=3))


def test_unprofitable_payer_means_infinite_break_even():
    a = Assumptions(admin_minutes_per_payment=600, plan_mix={1: 1.0}, renewal_prob=0.0)
    assert net_value_per_payer(a) < 0 and math.isinf(break_even_conversion(a))
    assert math.isinf(signups_to_cover_fixed_cost(a, 10))


def test_signups_needed_scales_with_fixed_cost():
    a = Assumptions()
    assert signups_to_cover_fixed_cost(a, 20) == pytest.approx(2 * signups_to_cover_fixed_cost(a, 10))


def test_simulation_is_reproducible_and_centred_on_analytic_value():
    a = Assumptions()
    s1, s2 = simulate_cohort(a, 1000, 3000, seed=5), simulate_cohort(a, 1000, 3000, seed=5)
    assert s1.equals(s2)
    analytic = 1000 * contribution_per_signup(a)
    assert abs(s1["profit"].mean() - analytic) < 0.15 * abs(analytic)
    assert (s1["revenue"] >= 0).all() and s1["profit"].std() > 0
    assert s1["conversion"].between(0, 1).all()


def test_acquisition_cost_raises_break_even_and_max_cac_is_the_limit():
    a = Assumptions()
    cac = max_acquisition_cost(a)
    assert cac > 0
    assert contribution_per_signup(a.with_(acquisition_cost=cac)) == pytest.approx(0, abs=1e-12)
    assert break_even_conversion(a.with_(acquisition_cost=1.0)) > break_even_conversion(a)
    assert value_per_signup(a) == pytest.approx(a.conversion * net_value_per_payer(a))


def test_simulation_charges_acquisition_cost():
    a = Assumptions(acquisition_cost=0.5)
    s = simulate_cohort(a, 1000, 200, seed=1)
    assert (s["acquisition_cost"] == 500).all()
