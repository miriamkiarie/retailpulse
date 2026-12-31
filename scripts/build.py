"""Forecast, recommend order-up-to levels and replay the last weeks. Run after ingest."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from retailpulse import config, pipeline, warehouse  # noqa: E402


def main() -> None:
    cfg = config.load()
    con = warehouse.connect(config.ROOT / cfg["warehouse"])
    out = pipeline.build(con, cfg)
    for pol, s in out.items():
        print(
            f"{pol:9s} fill rate {s['fill_rate']:.3f}  empty shelves per 100 item-days {s['empty_per_100']:.1f}"
            f"  average units on shelf {s['avg_on_hand']:.1f}  P{cfg['service_level'] * 100:.0f} coverage "
            f"{s['coverage']:.3f}"
        )


if __name__ == "__main__":
    main()
