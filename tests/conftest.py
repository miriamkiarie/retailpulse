"""Test fixtures. All data here is small, made up and used only to check the code."""

from __future__ import annotations

import os
import time
import zipfile
from pathlib import Path

import pytest

from retailpulse import formats, warehouse
from retailpulse.ingest_core import Ingestor


def age(path: Path, seconds: float = 60) -> Path:
    t = time.time() - seconds
    os.utime(path, (t, t))
    return path


@pytest.fixture
def env(tmp_path):
    con = warehouse.connect(tmp_path / "wh.duckdb")
    cfg = {"m5": {"store_id": "CA_1", "dept_id": "FOODS_3", "max_items": 2}}
    ing = Ingestor(tmp_path, con, formats.detectors(cfg), min_age_s=5)
    return tmp_path, con, ing


def write_long(path: Path, rows: list[tuple]) -> Path:
    lines = ["date,store_id,item_id,units"] + [",".join(map(str, r)) for r in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return age(path)


def write_m5_zip(path: Path) -> Path:
    days = 3
    dcols = ",".join(f"d_{i}" for i in range(1, days + 1))
    sales = [
        f"id,item_id,dept_id,cat_id,store_id,state_id,{dcols}",
        "A_CA_1,A,FOODS_3,FOODS,CA_1,CA,1,2,3",
        "B_CA_1,B,FOODS_3,FOODS,CA_1,CA,0,0,5",
        "C_CA_1,C,FOODS_3,FOODS,CA_1,CA,9,9,9",
        "D_TX_1,D,FOODS_3,FOODS,TX_1,TX,4,4,4",
    ]
    cal = [
        "date,wm_yr_wk,weekday,wday,month,year,d,event_name_1,event_type_1,event_name_2,event_type_2,"
        "snap_CA,snap_TX,snap_WI"
    ]
    cal += [f"2011-01-{28 + i},11101,Sat,1,1,2011,d_{i},,,,,0,0,0" for i in range(1, days + 1)]
    price = ["store_id,item_id,wm_yr_wk,sell_price", "CA_1,A,11101,1.5", "CA_1,B,11101,2.0"]
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("sales_train_evaluation.csv", "\n".join(sales) + "\n")
        z.writestr("calendar.csv", "\n".join(cal) + "\n")
        z.writestr("sell_prices.csv", "\n".join(price) + "\n")
    return age(path)
