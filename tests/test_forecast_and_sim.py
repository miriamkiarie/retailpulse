import numpy as np
import pytest

from retailpulse.forecast import naive_level, quantile_forecast, rolling_totals
from retailpulse.simulate import simulate, summarise


def test_rolling_totals_by_hand():
    # 1,2,3,4 with h=2 -> 3,5,7
    assert rolling_totals(np.array([[1, 2, 3, 4]]), 2).tolist() == [[3, 5, 7]]


def test_constant_demand_forecast_is_exact():
    p50, p90 = quantile_forecast(np.full((1, 60), 2.0), 14, 0.9)
    assert p50[0] == pytest.approx(28) and p90[0] == pytest.approx(28)


def test_service_quantile_is_higher_for_noisy_demand():
    rng = np.random.default_rng(0)
    p50, p90 = quantile_forecast(rng.poisson(3, (1, 200)), 7, 0.9)
    assert p90[0] > p50[0]


def test_naive_rule_uses_last_28_days_only():
    x = np.concatenate([np.full(100, 10.0), np.full(28, 1.0)])[None, :]
    assert naive_level(x, 14)[0] == pytest.approx(14)


def test_forecast_uses_no_future_data():
    rng = np.random.default_rng(1)
    x = rng.poisson(5, (3, 300)).astype(float)
    a = simulate(x, 200, "forecast", 3, 7, 0.9, 182)
    y = x.copy()
    y[:, 260:] = 1000  # change the future far beyond day 259
    b = simulate(y, 200, "forecast", 3, 7, 0.9, 182)
    # stock decisions up to day 259 cannot depend on days >= 260
    assert np.array_equal(a.on_hand[:, :56], b.on_hand[:, :56])


def test_constant_demand_never_runs_out_and_fills_everything():
    x = np.full((2, 300), 1.0)
    r = simulate(x, 200, "forecast", 2, 2, 0.9, 182)
    s = summarise(r)
    assert s["fill_rate"] == pytest.approx(1.0) and s["lost_units"] == 0


def test_more_safety_stock_never_lowers_fill_rate():
    rng = np.random.default_rng(2)
    x = rng.poisson(4, (20, 320)).astype(float)
    low = summarise(simulate(x, 200, "forecast", 7, 7, 0.6, 182))
    high = summarise(simulate(x, 200, "forecast", 7, 7, 0.95, 182))
    assert high["fill_rate"] >= low["fill_rate"] and high["avg_on_hand"] > low["avg_on_hand"]


def test_needs_enough_history():
    with pytest.raises(ValueError):
        simulate(np.ones((1, 100)), 50, "forecast", 7, 7, 0.9, 182)
