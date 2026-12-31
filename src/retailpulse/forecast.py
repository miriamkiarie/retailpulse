"""Forecast the TOTAL demand over the next H = lead + review days, directly.

Why the total and not day by day: a buyer's question is "will what I order now last until the
next delivery after this one?". Adding up ten daily 90% forecasts does not give a 90% forecast
of the ten-day total; it overshoots, because bad days and good days partly cancel out.

Method (empirical quantiles, deliberately simple and explainable):
for one item, take its last `history_days` of daily sales, compute every H-day running total,
and read off the median (P50) and the service-level quantile (for example P90) of those totals.
"There were 160 fortnights in the last half year; in 9 of every 10 of them we sold 31 or fewer."
"""

from __future__ import annotations

import numpy as np


def rolling_totals(daily: np.ndarray, h: int) -> np.ndarray:
    """All H-day running totals along the last axis. daily: (items, days) -> (items, days - h + 1)."""
    if daily.shape[-1] < h:
        raise ValueError(f"need at least {h} days of history, got {daily.shape[-1]}")
    c = np.cumsum(np.concatenate([np.zeros(daily.shape[:-1] + (1,)), daily], axis=-1), axis=-1)
    return c[..., h:] - c[..., :-h]


def quantile_forecast(daily: np.ndarray, h: int, service_level: float) -> tuple[np.ndarray, np.ndarray]:
    """P50 and P(service_level) of the H-day total, per item. Uses only the data it is given."""
    totals = rolling_totals(np.asarray(daily, dtype=float), h)
    return np.quantile(totals, 0.5, axis=-1), np.quantile(totals, service_level, axis=-1)


def naive_level(daily: np.ndarray, h: int, lookback: int = 28) -> np.ndarray:
    """The common buyer rule: average daily sales over the last 4 weeks, times H days."""
    return np.asarray(daily, dtype=float)[..., -lookback:].mean(axis=-1) * h
