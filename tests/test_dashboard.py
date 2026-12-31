"""Smoke test: the dashboard runs end to end on a small made-up warehouse without errors."""

from pathlib import Path

import numpy as np
import pandas as pd
from streamlit.testing.v1 import AppTest

from retailpulse import pipeline, warehouse

APP = str(Path(__file__).resolve().parents[1] / "app" / "dashboard.py")


def test_dashboard_renders_all_tabs(tmp_path, monkeypatch):
    db = tmp_path / "w.duckdb"
    con = warehouse.connect(db)
    rng = np.random.default_rng(4)
    dates = pd.date_range("2024-01-01", periods=320, freq="D")
    df = pd.DataFrame(
        [(f"I{i}", "S1", d.date(), int(rng.poisson(3))) for i in range(3) for d in dates],
        columns=["item_id", "store_id", "date", "units"],
    )
    con.register("df", df)
    con.execute("INSERT INTO fact_sales SELECT item_id, store_id, date, units, NULL, 'test' FROM df")
    cfg = {"lead_days": 7, "review_days": 7, "service_level": 0.9, "history_days": 182, "sim_days": 112}
    out = pipeline.build(con, cfg)
    con.close()
    monkeypatch.setenv("RETAILPULSE_WAREHOUSE", str(db))
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception
    assert "Shelves empty per 100 item-days" in [m.label for m in at.metric]
    assert any("replay" in m.value for m in at.markdown)
    shelf = next(m for m in at.metric if m.label == "Average units on the shelf per item")
    assert shelf.value == f"{out['forecast']['avg_on_hand']:.1f}"  # already per item: do not divide again


def test_dashboard_explains_what_to_do_when_empty(tmp_path, monkeypatch):
    monkeypatch.setenv("RETAILPULSE_WAREHOUSE", str(tmp_path / "missing.duckdb"))
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception and "No warehouse yet" in at.info[0].value
