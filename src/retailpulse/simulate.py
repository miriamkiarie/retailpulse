"""Replay past days to compare two ordering rules on the same real demand.

Each review day (every `review_days`), the rule sets an order-up-to level S. The order is
S minus what is on the shelf and already on order. It arrives `lead_days` later.
Each day, sales = min(stock, demand). Unmet demand is lost.

Honest limit: past sales are themselves capped by past stock, so true demand on days the
real shop ran out is unknown. The replay treats recorded sales as demand.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .forecast import naive_level, quantile_forecast, rolling_totals


@dataclass
class SimResult:
    policy: str
    on_hand: np.ndarray  # (items, days) end-of-day stock
    sold: np.ndarray  # (items, days)
    demand: np.ndarray  # (items, days)
    coverage: float  # share of reviews where the next H-day demand was <= the level set


def simulate(
    history: np.ndarray,
    start: int,
    policy: str,
    lead_days: int,
    review_days: int,
    service_level: float,
    history_days: int,
) -> SimResult:
    """history: (items, days) daily sales. Replay days start..end. Levels use only days before each review."""
    items, total_days = history.shape
    h = lead_days + review_days
    if start < history_days:
        raise ValueError("start must leave history_days of history before it")
    days = total_days - start
    on_hand = np.zeros((items, days), dtype=float)
    sold = np.zeros((items, days), dtype=float)
    demand = history[:, start:].astype(float)
    arrivals = np.zeros((items, days + lead_days + 1))
    stock = np.zeros(items)
    on_order = np.zeros(items)
    hits, checks = 0, 0
    for t in range(days):
        stock += arrivals[:, t]
        on_order -= arrivals[:, t]
        if t % review_days == 0:
            past = history[:, start + t - history_days : start + t]  # only the past: no leakage
            if policy == "forecast":
                _, level = quantile_forecast(past, h, service_level)
            elif policy == "naive":
                level = naive_level(past, h)
            else:
                raise ValueError(policy)
            level = np.ceil(level)
            if t == 0:
                stock = level.copy()  # both rules start with a full shelf
            else:
                order = np.maximum(0, level - stock - on_order)
                on_order += order
                arrivals[:, t + lead_days] += order
            if t + h <= days:
                future = demand[:, t : t + h].sum(axis=1)
                hits += int((future <= level).sum())
                checks += items
        s = np.minimum(stock, demand[:, t])
        sold[:, t] = s
        stock -= s
        on_hand[:, t] = stock
    return SimResult(policy, on_hand, sold, demand, hits / checks if checks else float("nan"))


def summarise(r: SimResult) -> dict:
    d = r.demand.sum()
    return {
        "policy": r.policy,
        "fill_rate": float(r.sold.sum() / d) if d else float("nan"),
        "empty_per_100": float(100 * (r.on_hand <= 0).mean()),
        "avg_on_hand": float(r.on_hand.mean()),
        "lost_units": int(round(d - r.sold.sum())),
        "coverage": float(r.coverage),
    }


__all__ = ["simulate", "summarise", "SimResult", "rolling_totals"]
