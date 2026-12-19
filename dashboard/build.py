"""Builds the dashboard web page (site/index.html) from the price history.

    python -m dashboard.build                     uses data/history.sqlite
    python -m dashboard.build --sample-note       adds a "sample data" banner
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sqlite3
from pathlib import Path

from scanner import config

TEMPLATE = Path(__file__).with_name("template.html")


def route_data(db: sqlite3.Connection, w: config.Watch) -> dict:
    rows = db.execute(
        "SELECT searched_at, cheapest, google_typical_low, google_typical_high, google_price_level, offers_json"
        " FROM searches WHERE watch_id=? ORDER BY searched_at",
        (w.id,),
    ).fetchall()
    points = [{"t": r[0], "p": r[1]} for r in rows if r[1] is not None]
    latest = next((r for r in reversed(rows) if r[1] is not None), None)
    return {
        "name": w.name,
        "route": f"{'/'.join(w.origin)} → {'/'.join(w.destination)}",
        "dates": w.dates_text,
        "cabin": w.cabin.replace("_", " "),
        "target": w.target_price,
        "dropPercent": w.drop_percent,
        "points": points,
        "typical": [latest[2], latest[3]] if latest and latest[2] else None,
        "level": latest[4] if latest else None,
        "options": json.loads(latest[5])[:5] if latest and latest[5] else [],
    }


def build(config_path="watches.yaml", db_path="data/history.sqlite", out="site/index.html", sample_note=False) -> Path:
    settings, watches = config.load(config_path)
    db = sqlite3.connect(db_path)
    try:
        routes = [route_data(db, w) for w in watches if w.enabled]
    finally:
        db.close()
    payload = {
        "currency": settings.currency,
        "updated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "timezone": settings.timezone,
        "sample": sample_note,
        "routes": routes,
    }
    html = TEMPLATE.read_text().replace("/*__DATA__*/null", json.dumps(payload).replace("</", "<\\/"))
    out_path = Path(out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html)
    return out_path


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--config", default="watches.yaml")
    p.add_argument("--db", default="data/history.sqlite")
    p.add_argument("--out", default="site/index.html")
    p.add_argument("--sample-note", action="store_true")
    a = p.parse_args()
    print(f"Wrote {build(a.config, a.db, a.out, a.sample_note)}")
