"""Makes a history file with made-up prices, to preview the dashboard.

    python -m dashboard.sample_history /tmp/sample.sqlite
"""
from __future__ import annotations

import datetime as dt
import json
import random
import sys
from pathlib import Path

from scanner import config
from scanner.history import History
from scanner.sources import serpapi

FIXTURE = Path(__file__).parent.parent / "tests" / "fixtures" / "serpapi_lhr_tyo.json"


def make(path: str, days: int = 30, seed: int = 7) -> None:
    rng = random.Random(seed)
    _, watches = config.load()
    history = History(path)
    base = serpapi.parse(json.loads(FIXTURE.read_text()))
    end = dt.datetime.now(dt.timezone.utc).replace(minute=0, second=0, microsecond=0)
    for w in watches:
        price = 820.0
        for k in range(days * 2):
            when = end - dt.timedelta(hours=12 * (days * 2 - 1 - k))
            price += rng.gauss(0, 14) + (760 - price) * 0.08
            if days * 2 - 18 <= k <= days * 2 - 15:   # a short flash sale
                price -= 45
            p = int(round(price))
            result = serpapi.parse(json.loads(FIXTURE.read_text()))
            for o in result.offers:
                o.price = p + (o.price - base.cheapest.price)
            # Google's own daily history: about two months before each check
            g, pts = 860.0, []
            for day in range(60, 0, -1):
                g += rng.gauss(0, 10) + (800 - g) * 0.1
                pts.append([int((when - dt.timedelta(days=day)).timestamp()), int(g)])
            result.google_price_points = pts
            history.record(w.id, result, "GBP", when)
    history.close()


if __name__ == "__main__":
    make(sys.argv[1] if len(sys.argv) > 1 else "/tmp/sample.sqlite")
