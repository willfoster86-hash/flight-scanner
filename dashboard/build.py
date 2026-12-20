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

from dataclasses import asdict, fields

from scanner import config, preferences
from scanner.history import History
from scanner.models import Offer

from .links import google_flights_link

TEMPLATE = Path(__file__).with_name("template.html")


def ranked_options(w: config.Watch, offers_json: str | None, currency: str = "GBP") -> list[dict]:
    known = {f.name for f in fields(Offer)}
    offers = [Offer(**{k: v for k, v in o.items() if k in known}) for o in json.loads(offers_json or "[]")]
    out = []
    for o in preferences.rank(offers, w.prefer_direct, w.prefer_alliances)[: w.summary_options]:
        d = asdict(o)
        d["tags"] = preferences.tags(o, w.prefer_alliances)
        d["stops_text"] = o.stops_text
        d["link"] = google_flights_link(w, o, currency)
        out.append(d)
    return out


def google_history(rows) -> list[dict]:
    """Google's daily prices from every check, merged (the latest check wins for each day)."""
    by_day = {}
    for row in rows:
        for ts, price in json.loads(row[6] or "[]"):
            day = dt.datetime.fromtimestamp(ts, dt.timezone.utc).date().isoformat()
            by_day[day] = price
    return [{"t": f"{day}T12:00:00Z", "p": p} for day, p in sorted(by_day.items())]


def route_data(db: sqlite3.Connection, w: config.Watch, currency: str = "GBP") -> dict:
    rows = db.execute(
        "SELECT searched_at, cheapest, google_typical_low, google_typical_high, google_price_level, offers_json,"
        " google_history_json"
        " FROM searches WHERE watch_id=? ORDER BY searched_at",
        (w.id,),
    ).fetchall()
    overall = [{"t": r[0], "p": r[1]} for r in rows if r[1] is not None]
    if w.take:
        # Worked out from each check's saved options, so changing the rule also redraws the past
        known = {f.name for f in fields(Offer)}
        points = []
        for r in rows:
            offers = [Offer(**{k: v for k, v in o.items() if k in known}) for o in json.loads(r[5] or "[]")]
            best = preferences.best_to_take(offers, w.take)
            if best:
                points.append({"t": r[0], "p": best.price})
    else:
        points = overall
    latest = next((r for r in reversed(rows) if r[1] is not None), None)
    return {
        "name": w.name,
        "route": f"{'/'.join(w.origin)} → {'/'.join(w.destination)}",
        "dates": w.dates_text,
        "cabin": w.cabin.replace("_", " "),
        "target": w.target_price,
        "dropPercent": w.drop_percent,
        "points": points,
        "overall": overall if w.take else [],
        "takeLabel": w.take.describe() if w.take else None,
        "typical": [latest[2], latest[3]] if latest and latest[2] else None,
        "level": latest[4] if latest else None,
        "options": ranked_options(w, latest[5] if latest else None, currency),
        "google": google_history(rows),
        "preferences": (["direct"] if w.prefer_direct else []) + [a.lower().replace("_", " ") for a in w.prefer_alliances],
    }


def build(config_path="watches.yaml", db_path="data/history.sqlite", out="site/index.html", sample_note=False) -> Path:
    settings, watches = config.load(config_path)
    db = History(db_path).db   # opening it also upgrades older history files
    try:
        routes = [route_data(db, w, settings.currency) for w in watches if w.enabled]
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
