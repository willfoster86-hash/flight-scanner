"""Keeps every price we see in a small database file (data/history.sqlite)."""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
from dataclasses import asdict
from pathlib import Path

from .models import SearchResult

SCHEMA = """
CREATE TABLE IF NOT EXISTS searches (
    id INTEGER PRIMARY KEY,
    watch_id TEXT NOT NULL,
    searched_at TEXT NOT NULL,          -- UTC, ISO format
    source TEXT NOT NULL,
    cheapest INTEGER,                   -- NULL when no flights were found
    currency TEXT,
    google_lowest INTEGER,
    google_typical_low INTEGER,
    google_typical_high INTEGER,
    google_price_level TEXT,
    offers_json TEXT,
    google_history_json TEXT            -- Google's recent daily prices: [[unix time, price], ...]
);
CREATE INDEX IF NOT EXISTS searches_watch ON searches(watch_id, searched_at);
CREATE TABLE IF NOT EXISTS alerts (
    watch_id TEXT PRIMARY KEY,
    price INTEGER NOT NULL,             -- price of the last deal we told you about
    alerted_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


def _iso(t: dt.datetime) -> str:
    return t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class History:
    def __init__(self, path: str | Path = "data/history.sqlite"):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.executescript(SCHEMA)
        # Older history files don't have this column yet
        cols = {r[1] for r in self.db.execute("PRAGMA table_info(searches)")}
        if "google_history_json" not in cols:
            self.db.execute("ALTER TABLE searches ADD COLUMN google_history_json TEXT")

    def close(self):
        self.db.commit()
        self.db.close()

    # --- searches -------------------------------------------------------
    def record(self, watch_id: str, result: SearchResult, currency: str, when: dt.datetime) -> None:
        cheapest = result.cheapest
        offers = sorted(result.offers, key=lambda o: o.price)[:40]
        self.db.execute(
            "INSERT INTO searches (watch_id, searched_at, source, cheapest, currency, google_lowest,"
            " google_typical_low, google_typical_high, google_price_level, offers_json, google_history_json)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                watch_id, _iso(when), result.source, cheapest.price if cheapest else None, currency,
                result.google_lowest, result.google_typical_low, result.google_typical_high,
                result.google_price_level, json.dumps([asdict(o) for o in offers]),
                json.dumps(result.google_price_points) if result.google_price_points else None,
            ),
        )
        self.db.commit()

    def prices_since(self, watch_id: str, since: dt.datetime) -> list[int]:
        rows = self.db.execute(
            "SELECT cheapest FROM searches WHERE watch_id=? AND searched_at>=? AND cheapest IS NOT NULL",
            (watch_id, _iso(since)),
        )
        return [r[0] for r in rows]

    def lowest_ever(self, watch_id: str) -> int | None:
        return self.db.execute("SELECT MIN(cheapest) FROM searches WHERE watch_id=?", (watch_id,)).fetchone()[0]

    def latest_before(self, watch_id: str, before: dt.datetime) -> int | None:
        row = self.db.execute(
            "SELECT cheapest FROM searches WHERE watch_id=? AND searched_at<? AND cheapest IS NOT NULL"
            " ORDER BY searched_at DESC LIMIT 1",
            (watch_id, _iso(before)),
        ).fetchone()
        return row[0] if row else None

    def metered_searches_in_month(self, sources: set[str], when: dt.datetime) -> int:
        month = when.astimezone(dt.timezone.utc).strftime("%Y-%m")
        marks = ",".join("?" for _ in sources)
        return self.db.execute(
            f"SELECT COUNT(*) FROM searches WHERE substr(searched_at,1,7)=? AND source IN ({marks})",
            (month, *sorted(sources)),
        ).fetchone()[0]

    # --- alerts (so the same deal isn't sent twice) ----------------------
    def last_alert_price(self, watch_id: str) -> int | None:
        row = self.db.execute("SELECT price FROM alerts WHERE watch_id=?", (watch_id,)).fetchone()
        return row[0] if row else None

    def set_alert(self, watch_id: str, price: int, when: dt.datetime) -> None:
        self.db.execute(
            "INSERT INTO alerts (watch_id, price, alerted_at) VALUES (?,?,?)"
            " ON CONFLICT(watch_id) DO UPDATE SET price=excluded.price, alerted_at=excluded.alerted_at",
            (watch_id, price, _iso(when)),
        )
        self.db.commit()

    def clear_alert(self, watch_id: str) -> None:
        self.db.execute("DELETE FROM alerts WHERE watch_id=?", (watch_id,))
        self.db.commit()

    # --- small settings remembered between runs ---------------------------
    def get_meta(self, key: str) -> str | None:
        row = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def set_meta(self, key: str, value: str) -> None:
        self.db.execute(
            "INSERT INTO meta (key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
        self.db.commit()
