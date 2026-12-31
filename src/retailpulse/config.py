from __future__ import annotations

import os
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def load(path: Path | None = None) -> dict:
    p = path or ROOT / "configs" / "retailpulse.yaml"
    cfg = yaml.safe_load(p.read_text(encoding="utf-8"))
    if os.environ.get("RETAILPULSE_WAREHOUSE"):  # lets tests point the app at a temporary warehouse
        cfg["warehouse"] = os.environ["RETAILPULSE_WAREHOUSE"]
    return cfg
