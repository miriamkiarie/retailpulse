"""The two sales formats the ingestor accepts, and the merge rules they share.

Format A, "long CSV": one row per item, store and day.
    Required columns: date, store_id, item_id, units. Optional: price.
Format B, "M5 zip": the m5-forecasting-accuracy.zip from Kaggle or Zenodo.
    Only the subset in configs/retailpulse.yaml (store, department, number of items) is loaded,
    because the full file is 30,490 items x 1,941 days, about 59 million rows.
"""

from __future__ import annotations

import tempfile
import zipfile
from pathlib import Path

import duckdb

from .ingest_core import Detector, RejectFile, read_header

LONG_REQUIRED = {"date", "store_id", "item_id", "units"}


# ---------- shared merge rules ------------------------------------------------------
def merge_stage(con: duckdb.DuckDBPyConnection, sha: str) -> int:
    """Move rows from stg_sales into fact_sales, enforcing the rules. Returns rows added."""
    bad = con.execute(
        "SELECT count(*) FROM stg_sales WHERE units IS NULL OR units < 0 OR date IS NULL "
        "OR item_id IS NULL OR store_id IS NULL"
    ).fetchone()[0]
    if bad:
        raise RejectFile(f"{bad} rows have a missing key, a missing date or negative units")
    dup = con.execute(
        "SELECT count(*) FROM (SELECT item_id, store_id, date FROM stg_sales GROUP BY ALL HAVING count(*) > 1)"
    ).fetchone()[0]
    if dup:
        raise RejectFile(f"{dup} item-store-days appear more than once inside the file")
    conflict = con.execute(
        "SELECT s.item_id, s.store_id, s.date, f.units, s.units FROM stg_sales s "
        "JOIN fact_sales f USING (item_id, store_id, date) WHERE f.units <> s.units LIMIT 1"
    ).fetchone()
    if conflict:
        n = con.execute(
            "SELECT count(*) FROM stg_sales s JOIN fact_sales f USING (item_id, store_id, date) "
            "WHERE f.units <> s.units"
        ).fetchone()[0]
        i, st, d, old, new = conflict
        raise RejectFile(
            f"{n} days already stored with different units (e.g. {i} at {st} on {d}: stored {old}, file {new}). "
            "A corrected file needs a person to approve it."
        )
    gap = con.execute(
        """
        SELECT s.store_id, f.last_date, s.first_date FROM
          (SELECT store_id, min(date) AS first_date FROM stg_sales GROUP BY store_id) s
          JOIN (SELECT store_id, max(date) AS last_date FROM fact_sales GROUP BY store_id) f USING (store_id)
        WHERE s.first_date > f.last_date + INTERVAL 1 DAY LIMIT 1
        """
    ).fetchone()
    if gap:
        st, last, first = gap
        raise RejectFile(
            f"gap for store {st}: stored data ends {last}, file starts {first}. "
            "Missing days would look like zero sales."
        )
    before = con.execute("SELECT count(*) FROM fact_sales").fetchone()[0]
    con.execute(
        "INSERT INTO fact_sales SELECT s.item_id, s.store_id, s.date, s.units, s.price, ? FROM stg_sales s "
        "ANTI JOIN fact_sales f USING (item_id, store_id, date)",
        [sha],
    )
    return con.execute("SELECT count(*) FROM fact_sales").fetchone()[0] - before


# ---------- format A: long CSV -------------------------------------------------------
_LONG_SQL = """CREATE TEMP TABLE stg_sales AS
    SELECT CAST(item_id AS VARCHAR) AS item_id, CAST(store_id AS VARCHAR) AS store_id,
           TRY_CAST(date AS DATE) AS date, TRY_CAST(units AS INTEGER) AS units, {price} AS price
    FROM read_csv(?, header=true, all_varchar=true)"""
def _long_matches(path: Path) -> bool:
    if path.suffix.lower() not in (".csv", ".tsv", ".txt"):
        return False
    head = read_header(path)
    sep = "\t" if "\t" in head else ","
    return LONG_REQUIRED <= {c.strip() for c in head.split(sep)}


def _long_load(path: Path, con: duckdb.DuckDBPyConnection, sha: str) -> int:
    con.execute("DROP TABLE IF EXISTS stg_sales")
    head = read_header(path)
    price = "TRY_CAST(price AS DOUBLE)" if "price" in head.split(",") + head.split("\t") else "NULL::DOUBLE"
    con.execute(_LONG_SQL.replace("{price}", price), [str(path)])  # price is one of two fixed strings
    return merge_stage(con, sha)


# ---------- format B: M5 zip ----------------------------------------------------------
M5_FILES = ("calendar.csv", "sell_prices.csv")


def _m5_matches(path: Path) -> bool:
    if path.suffix.lower() != ".zip":
        return False
    with zipfile.ZipFile(path) as z:
        names = {Path(n).name for n in z.namelist()}
    has_sales = any(n.startswith("sales_train_") for n in names)
    return has_sales and all(f in names for f in M5_FILES)


def make_m5_loader(store_id: str, dept_id: str, max_items: int) -> Detector:
    def load(path: Path, con: duckdb.DuckDBPyConnection, sha: str) -> int:
        with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(path) as z:
            members = {Path(n).name: n for n in z.namelist()}
            # evaluation has 28 more days than validation; prefer it
            sales_name = (
                "sales_train_evaluation.csv"
                if "sales_train_evaluation.csv" in members
                else "sales_train_validation.csv"
            )
            for name in (sales_name, *M5_FILES):
                if name not in members:
                    raise RejectFile(f"M5 zip is missing {name}")
                target = Path(tmp) / name
                with z.open(members[name]) as src, target.open("wb") as dst:
                    while block := src.read(1 << 20):
                        dst.write(block)
            sales, cal, prices = (str(Path(tmp) / n) for n in (sales_name, *M5_FILES))
            con.execute("DROP TABLE IF EXISTS m5_wide")
            con.execute(
                "CREATE TEMP TABLE m5_wide AS SELECT * FROM read_csv_auto(?, header=true) "
                "WHERE store_id = ? AND dept_id = ? ORDER BY item_id LIMIT ?",
                [sales, store_id, dept_id, max_items],
            )
            if con.execute("SELECT count(*) FROM m5_wide").fetchone()[0] == 0:
                raise RejectFile(f"no rows for store {store_id} and department {dept_id}; check the config")
            con.execute("CREATE OR REPLACE TEMP TABLE m5_cal AS SELECT * FROM read_csv_auto(?)", [cal])
            con.execute("CREATE OR REPLACE TEMP TABLE m5_price AS SELECT * FROM read_csv_auto(?)", [prices])
            con.execute("DROP TABLE IF EXISTS stg_sales")
            con.execute(
                """CREATE TEMP TABLE stg_sales AS
                   WITH long AS (
                     UNPIVOT m5_wide ON COLUMNS('^d_[0-9]+$') INTO NAME d VALUE units)
                   SELECT l.item_id, l.store_id, c.date::DATE AS date, l.units::INTEGER AS units,
                          p.sell_price::DOUBLE AS price
                   FROM long l JOIN m5_cal c ON c.d = l.d
                   LEFT JOIN m5_price p ON p.store_id = l.store_id AND p.item_id = l.item_id
                        AND p.wm_yr_wk = c.wm_yr_wk"""
            )
            con.execute(
                """INSERT INTO dim_calendar SELECT date::DATE, weekday, event_name_1 FROM m5_cal
                   ANTI JOIN dim_calendar d ON d.date = m5_cal.date::DATE"""
            )
            return merge_stage(con, sha)

    return Detector("m5_zip", _m5_matches, load)


def detectors(cfg: dict) -> list[Detector]:
    m5 = cfg.get("m5", {})
    return [
        make_m5_loader(m5.get("store_id", "CA_1"), m5.get("dept_id", "FOODS_3"), int(m5.get("max_items", 200))),
        Detector("long_csv", _long_matches, _long_load),
    ]
