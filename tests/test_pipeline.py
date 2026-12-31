import numpy as np
import pandas as pd

from retailpulse import pipeline, warehouse


def test_build_writes_every_output_table(tmp_path):
    con = warehouse.connect(tmp_path / "w.duckdb")
    rng = np.random.default_rng(3)
    dates = pd.date_range("2024-01-01", periods=320, freq="D")
    df = pd.DataFrame(
        [(f"I{i}", "S1", d.date(), int(rng.poisson(2 + i))) for i in range(4) for d in dates],
        columns=["item_id", "store_id", "date", "units"],
    )
    con.register("df", df)
    con.execute("INSERT INTO fact_sales SELECT item_id, store_id, date, units, NULL, 'test' FROM df")
    cfg = {"lead_days": 7, "review_days": 7, "service_level": 0.9, "history_days": 182, "sim_days": 112}
    out = pipeline.build(con, cfg)
    assert set(out) == {"naive", "forecast"}
    assert con.execute("SELECT count(*) FROM fact_forecast").fetchone()[0] == 4
    assert con.execute("SELECT count(*) FROM fact_order_reco").fetchone()[0] == 4
    assert con.execute("SELECT count(*) FROM sim_daily").fetchone()[0] == 2 * 112
    lo, hi = con.execute("SELECT min(order_up_to), max(order_up_to) FROM fact_order_reco").fetchone()
    assert 0 < lo <= hi
