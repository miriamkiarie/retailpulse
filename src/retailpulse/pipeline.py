"""Build step: read fact_sales, forecast, recommend levels, replay, write results.

Rebuilds its output tables completely each run (small data, simplest correct choice).
"""

from __future__ import annotations

import duckdb
import numpy as np
import pandas as pd

from .forecast import naive_level, quantile_forecast
from .simulate import simulate, summarise


def sales_matrix(con: duckdb.DuckDBPyConnection) -> tuple[pd.DataFrame, np.ndarray, pd.DatetimeIndex]:
    df = con.execute("SELECT item_id, store_id, date, units FROM fact_sales").df()
    if df.empty:
        raise RuntimeError("fact_sales is empty: run scripts/ingest.py first")
    df["date"] = pd.to_datetime(df["date"])
    wide = df.pivot_table(index=["item_id", "store_id"], columns="date", values="units", aggfunc="sum")
    dates = pd.date_range(wide.columns.min(), wide.columns.max(), freq="D")
    wide = wide.reindex(columns=dates).fillna(0)  # a missing day inside a series = no sales recorded
    keys = wide.index.to_frame(index=False)
    return keys, wide.to_numpy(dtype=float), dates


def build(con: duckdb.DuckDBPyConnection, cfg: dict) -> dict:
    lead, review = int(cfg["lead_days"]), int(cfg["review_days"])
    sl, hist_days, sim_days = float(cfg["service_level"]), int(cfg["history_days"]), int(cfg["sim_days"])
    h = lead + review
    keys, x, dates = sales_matrix(con)
    if x.shape[1] < hist_days + sim_days:
        raise RuntimeError(f"need {hist_days + sim_days} days of sales, have {x.shape[1]}")

    # 1. today's forecast and order-up-to level, from the most recent history
    past = x[:, -hist_days:]
    p50, ps = quantile_forecast(past, h, sl)
    as_of = dates[-1].date()
    fc = keys.assign(
        as_of=as_of, horizon_days=h, p50=p50, p_service=ps, service_level=sl, avg_daily_28d=past[:, -28:].mean(axis=1)
    )
    reco = keys.assign(
        as_of=as_of, order_up_to=np.ceil(ps).astype(int), naive_order_up_to=np.ceil(naive_level(past, h)).astype(int)
    )
    con.register("fc", fc)  # lets SQL read the pandas table by name
    con.register("reco", reco)
    con.execute("DELETE FROM fact_forecast")
    con.execute(
        "INSERT INTO fact_forecast SELECT as_of, item_id, store_id, horizon_days, p50, p_service, "
        "service_level, avg_daily_28d FROM fc"
    )
    con.execute("DELETE FROM fact_order_reco")
    con.execute("INSERT INTO fact_order_reco SELECT as_of, item_id, store_id, order_up_to, naive_order_up_to FROM reco")

    # 2. replay the last sim_days with both rules on the same demand
    start = x.shape[1] - sim_days
    con.execute("DELETE FROM sim_daily")
    con.execute("DELETE FROM sim_summary")
    out = {}
    for pol in ("naive", "forecast"):
        r = simulate(x, start, pol, lead, review, sl, hist_days)
        s = summarise(r)
        out[pol] = s
        daily = pd.DataFrame(
            {
                "policy": pol,
                "date": dates[start:].date,
                "item_days": x.shape[0],
                "empty_shelf": (r.on_hand <= 0).sum(axis=0),
                "demand": r.demand.sum(axis=0).astype(int),
                "sold": r.sold.sum(axis=0).astype(int),
                "on_hand": r.on_hand.sum(axis=0).astype(int),
            }
        )
        con.register("daily", daily)
        con.execute("INSERT INTO sim_daily SELECT * FROM daily")
        con.execute(
            "INSERT INTO sim_summary VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                pol,
                s["fill_rate"],
                s["empty_per_100"],
                s["avg_on_hand"],
                s["lost_units"],
                s["coverage"],
                x.shape[0],
                dates[start].date(),
                dates[-1].date(),
            ],
        )
    return out
