"""RetailPulse dashboard for buyers. Run:  streamlit run app/dashboard.py

Reads the warehouse read-only, so it can never change your data.
"""

from __future__ import annotations

import sys
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from retailpulse import config, warehouse  # noqa: E402

BLUE, GREY = "#257de0", "#8c8c8c"
st.set_page_config(page_title="RetailPulse", layout="wide")
cfg = config.load()
db = config.ROOT / cfg["warehouse"]
if not db.exists():
    st.title("RetailPulse")
    st.info(
        "No warehouse yet. Put sales files in data/inbox, run `python scripts/ingest.py`, "
        "then `python scripts/build.py`, then reload this page."
    )
    st.stop()
con = warehouse.connect(db, read_only=True)


def q(sql: str, params: list | None = None) -> pd.DataFrame:
    return con.execute(sql, params or []).df()


st.title("RetailPulse: are we ordering the right amount?")
summary = q("SELECT * FROM sim_summary")
tab1, tab2, tab3, tab4 = st.tabs(["Summary for buyers", "Order list", "One item", "Data health"])

with tab1:
    if summary.empty:
        st.warning("No results yet. Run `python scripts/build.py`.")
    else:
        s = summary.set_index("policy")
        n, f = s.loc["naive"], s.loc["forecast"]
        st.markdown(
            f"**In a replay of {n.start_date:%d %b %Y} to {n.end_date:%d %b %Y} across {int(n['items'])} items, "
            f"ordering from the forecast left shelves empty on {f.empty_per_100:.1f} of every 100 item-days, "
            f"against {n.empty_per_100:.1f} with the usual rule, while holding "
            f"{100 * (f.avg_on_hand / n.avg_on_hand - 1):+.0f}% stock on average.**"
        )
        c1, c2, c3 = st.columns(3)
        c1.metric(
            "Shelves empty per 100 item-days",
            f"{f.empty_per_100:.1f}",
            f"{f.empty_per_100 - n.empty_per_100:+.1f} vs usual rule",
            delta_color="inverse",
        )
        c2.metric(
            "Demand served (fill rate)",
            f"{100 * f.fill_rate:.1f}%",
            f"{100 * (f.fill_rate - n.fill_rate):+.1f} points vs usual rule",
        )
        c3.metric(
            "Average units on the shelf per item",
            f"{f.avg_on_hand:.1f}",
            f"{f.avg_on_hand - n.avg_on_hand:+.1f} vs usual rule",
            delta_color="off",
        )
        d = q("""SELECT policy, date_trunc('week', date) AS week,
                        100.0 * sum(empty_shelf) / sum(item_days) AS empty_per_100
                 FROM sim_daily GROUP BY ALL ORDER BY week""")
        d["rule"] = d.policy.map({"naive": "Usual rule (last 4 weeks x days)", "forecast": "Forecast-based"})
        chart = (
            alt.Chart(d)
            .mark_line(point=True, strokeWidth=2)
            .encode(
                x=alt.X("week:T", title="Week"),
                y=alt.Y("empty_per_100:Q", title="Shelves empty per 100 item-days"),
                color=alt.Color(
                    "rule:N", scale=alt.Scale(range=[BLUE, GREY]), title=None, legend=alt.Legend(orient="top")
                ),
                tooltip=["week:T", "rule:N", alt.Tooltip("empty_per_100:Q", format=".1f")],
            )
            .properties(height=320)
        )
        st.altair_chart(chart, width="stretch")
        st.markdown(
            f"**How to read it:** each point is one week. Lower is better: fewer days with an empty shelf. "
            f"Both lines face exactly the same customer demand.\n\n"
            f"**What to do:** move the fastest-selling items to forecast-based ordering first, check the "
            f"Order list tab each order day, and review again after a month.\n\n"
            f"**What this does not prove:** this is a replay of past weeks, not a live trial. Past sales were "
            f"already limited by what was on the shelf, so true demand on empty days is unknown. Lead time "
            f"({cfg['lead_days']} days) and order frequency (every {cfg['review_days']} days) are assumptions "
            f"in configs/retailpulse.yaml."
        )
        st.caption(
            f"Forecast check: the {int(cfg['service_level'] * 100)}% level covered the next "
            f"{cfg['lead_days'] + cfg['review_days']} days of demand {100 * f.coverage:.0f}% of the time "
            f"(target {int(cfg['service_level'] * 100)}%)."
        )

with tab2:
    reco = q("""SELECT r.item_id, r.store_id, r.order_up_to, r.naive_order_up_to,
                       round(f.avg_daily_28d, 1) AS avg_daily_sales_28d, round(f.p50, 1) AS typical_demand
                FROM fact_order_reco r JOIN fact_forecast f USING (as_of, item_id, store_id)
                ORDER BY avg_daily_sales_28d DESC""")
    if reco.empty:
        st.warning("No recommendations yet. Run `python scripts/build.py`.")
    else:
        h = cfg["lead_days"] + cfg["review_days"]
        st.markdown(
            f"**Stock-up-to level** = enough to cover the next {h} days in "
            f"{int(cfg['service_level'] * 10)} cycles out of 10. "
            "**Order today** = level minus what is on the shelf minus what is already on order."
        )
        item = st.selectbox("Work out today's order for one item", reco.item_id + " @ " + reco.store_id)
        row = reco[(reco.item_id + " @ " + reco.store_id) == item].iloc[0]
        a, b = st.columns(2)
        shelf = a.number_input("Units on the shelf now", min_value=0, value=0, step=1)
        coming = b.number_input("Units already on order", min_value=0, value=0, step=1)
        st.success(f"Order **{max(0, int(row.order_up_to) - shelf - coming)}** units (level {int(row.order_up_to)}).")
        st.dataframe(
            reco.rename(
                columns={
                    "order_up_to": "stock-up-to level",
                    "naive_order_up_to": "usual-rule level",
                    "avg_daily_sales_28d": "avg daily sales (4 wks)",
                    "typical_demand": f"typical {h}-day demand",
                }
            ),
            width="stretch",
            hide_index=True,
        )

with tab3:
    items = q("SELECT DISTINCT item_id || ' @ ' || store_id AS k FROM fact_sales ORDER BY 1").k
    if len(items):
        k = st.selectbox("Item", items)
        i, s_ = k.split(" @ ")
        hist = q(
            """SELECT date_trunc('week', date) AS week, sum(units) AS units FROM fact_sales
                    WHERE item_id = ? AND store_id = ? GROUP BY 1 ORDER BY 1""",
            [i, s_],
        ).tail(52)
        st.altair_chart(
            alt.Chart(hist)
            .mark_bar(color=BLUE)
            .encode(
                x=alt.X("week:T", title="Week"), y=alt.Y("units:Q", title="Units sold"), tooltip=["week:T", "units:Q"]
            )
            .properties(height=280),
            width="stretch",
        )
        st.caption("Last 52 weeks of recorded sales. Weeks with zero may be weeks the shelf was empty.")

with tab4:
    st.markdown(
        "Every file that arrived, what happened to it and why. Quarantined files are in data/quarantine "
        "with a .reason.txt beside them."
    )
    st.dataframe(
        q(
            "SELECT received_at, status, kind, rows_loaded, file_name, reason FROM ops_file_ledger "
            "ORDER BY received_at DESC"
        ),
        width="stretch",
        hide_index=True,
    )
    st.dataframe(
        q(
            "SELECT count(*) AS rows, count(DISTINCT item_id) AS items, count(DISTINCT store_id) AS stores, "
            "min(date) AS first_day, max(date) AS last_day FROM fact_sales"
        ),
        hide_index=True,
    )
