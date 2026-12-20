import datetime as dt
import json
from pathlib import Path

import pytest

from scanner import config, deals, main
from scanner.history import History
from scanner.models import SearchResult, SourceError
from scanner.sources import serpapi

FIXTURE = Path(__file__).parent / "fixtures" / "serpapi_lhr_tyo.json"
ROOT = Path(__file__).parent.parent


def test_real_watches_file_loads():
    settings, watches = config.load(ROOT / "watches.yaml")
    assert settings.currency == "GBP"
    w = watches[0]
    assert w.origin == ["LHR"] and w.destination == ["HND", "NRT"]
    assert w.depart == dt.date(2027, 10, 14) and w.return_date == dt.date(2027, 10, 30)
    assert w.target_price == 1000 and w.max_stops is None and w.take.direct
    assert watches[1].destination == ["KIX"] and watches[1].prefer_alliances == ["ONEWORLD"]
    assert watches[1].target_price == 1150 and watches[1].take.max_hours == 20
    names = [x.name for x in watches]
    assert "London Heathrow to Fukuoka" not in names and "London to Hong Kong" in names
    china = next(x for x in watches if "Chengdu" in x.name)
    assert china.origin == ["LHR", "LGW"] and china.destination == ["CTU", "TFU", "CKG", "XIY"]


def test_bad_config_is_explained(tmp_path):
    f = tmp_path / "w.yaml"
    f.write_text("watches:\n  - name: X\n    from: LHR\n    to: HND\n    depart: 2027-10-14\n    return: 2027-10-01\n")
    with pytest.raises(config.ConfigError, match="before the departure"):
        config.load(f)


def test_serpapi_params():
    settings, watches = config.load(ROOT / "watches.yaml")
    p = serpapi.build_params(watches[0], settings, "KEY")
    assert p["departure_id"] == "LHR" and p["arrival_id"] == "HND,NRT"
    assert p["type"] == 1 and p["return_date"] == "2027-10-30"
    assert p["travel_class"] == 1 and p["currency"] == "GBP"
    assert "include_airlines" not in p and "stops" not in p


def test_serpapi_parse_picks_cheapest_and_skips_unpriced():
    r = serpapi.parse(json.loads(FIXTURE.read_text()))
    assert len(r.offers) == 2  # Qatar option has no price
    best = r.cheapest
    assert best.price == 684 and best.stops == 1 and best.to_airport == "NRT"
    assert "Finnair" in best.describe()
    assert (r.google_typical_low, r.google_typical_high) == (650, 950)
    assert r.google_price_history[-1] == 812


def test_serpapi_without_key_raises(monkeypatch):
    monkeypatch.delenv("SERPAPI_KEY", raising=False)
    settings, watches = config.load(ROOT / "watches.yaml")
    with pytest.raises(SourceError, match="SERPAPI_KEY"):
        serpapi.search(watches[0], settings)


@pytest.mark.parametrize(
    "price,target,own,google,last,deal,alert",
    [
        (480, 500, [], [], None, True, True),              # under target
        (480, 500, [], [], 490, True, True),               # dropped further: alert again
        (480, 500, [], [], 480, True, False),              # same deal: no repeat
        (700, 500, [900] * 5, [], None, True, True),       # 22% under own average
        (700, 500, [800] * 5, [], None, False, False),     # only 12.5% under
        (700, 500, [800] * 2, [900] * 10, None, True, True),  # too few own points: use Google's
        (700, None, [], [], None, False, False),           # no target, no history
    ],
)
def test_deal_rules(price, target, own, google, last, deal, alert):
    v = deals.evaluate(price, target, 20, own, google, last)
    assert v.is_deal is deal and v.should_alert is alert


def test_history_roundtrip(tmp_path):
    h = History(tmp_path / "h.sqlite")
    now = dt.datetime(2027, 1, 5, 7, tzinfo=dt.timezone.utc)
    r = serpapi.parse(json.loads(FIXTURE.read_text()))
    h.record("w", r, "GBP", now - dt.timedelta(days=1))
    r.offers = [o for o in r.offers if o.price != 684]
    h.record("w", r, "GBP", now)
    assert h.prices_since("w", now - dt.timedelta(days=30)) == [684, 912]
    assert h.lowest_ever("w") == 684
    assert h.latest_before("w", now) == 684
    assert h.metered_searches_in_month({"serpapi"}, now) == 2
    h.set_alert("w", 480, now)
    assert h.last_alert_price("w") == 480
    h.clear_alert("w")
    assert h.last_alert_price("w") is None


def test_full_run_with_sample(tmp_path, capsys, monkeypatch):
    for k in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "SMTP_HOST"):
        monkeypatch.delenv(k, raising=False)
    code = main.main([
        "--config", str(ROOT / "watches.yaml"), "--db", str(tmp_path / "h.sqlite"),
        "--sample", str(FIXTURE), "--summary", "always", "--dry-run",
    ])
    out = capsys.readouterr().out
    assert code == 0
    # Tokyo: the flight he'd take is the £912 JAL direct; the £684 Finnair is cheapest overall
    assert "Flights you'd take (direct): <b>£912</b>" in out
    assert "• Cheapest: <b>£684</b> Finnair · ✓ oneworld" in out
    assert "• Cheapest direct: <b>£912</b> Japan Airlines · ✓ direct, oneworld" in out
    assert "• Shortest layover: <b>£684</b> Finnair" in out
    assert "Target: £1,000 ✅" in out
    assert "Deal: London Heathrow to Tokyo" in out
    # Osaka rule (oneworld, up to 1 stop, under 20h): the £684 Finnair qualifies
    assert "Flights you'd take (oneworld, up to 1 stop, under 20h): <b>£684</b>" in out


def test_full_run_sends_deal(tmp_path, capsys, monkeypatch):
    data = json.loads(FIXTURE.read_text())
    data["best_flights"][0]["price"] = 955   # JAL direct
    data["best_flights"][1]["price"] = 455   # Finnair, 1 stop: cheapest, but not direct
    f = tmp_path / "cheap.json"
    f.write_text(json.dumps(data))
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    main.main(["--config", str(ROOT / "watches.yaml"), "--db", str(tmp_path / "h.sqlite"),
               "--sample", str(f), "--summary", "never", "--dry-run"])
    out = capsys.readouterr().out
    tokyo = out.split("===== Flight deal: London Heathrow to Tokyo")[1].split("=====")[1]
    assert "£955" in tokyo and "(direct)" in tokyo and "at or below your target of £1,000" in tokyo
    assert 'href="https://willfoster86-hash.github.io/flight-scanner/"' in tokyo
    assert "Japan Airlines" in tokyo


def test_take_rule_matching():
    from scanner import preferences
    from scanner.config import TakeRule
    from scanner.models import Offer

    rule = TakeRule(alliances=["ONEWORLD"], max_stops=1, max_hours=20)
    assert preferences.acceptable(Offer(price=1, airlines=["Finnair"], stops=1, duration_minutes=1100), rule)
    assert not preferences.acceptable(Offer(price=1, airlines=["Finnair"], stops=1, duration_minutes=1300), rule)
    assert not preferences.acceptable(Offer(price=1, airlines=["Korean Air"], stops=1, duration_minutes=900), rule)
    assert not preferences.acceptable(Offer(price=1, airlines=["Finnair"], stops=2, duration_minutes=900), rule)
    assert preferences.best_to_take([Offer(price=900, airlines=["X"], stops=1)], TakeRule(direct=True)) is None


def test_email_via_resend(tmp_path, monkeypatch):
    from scanner import alerts

    sent = {}

    class Resp:
        status_code = 200

    def fake_post(url, headers=None, json=None, timeout=None):
        sent.update(url=url, headers=headers, json=json)
        return Resp()

    for k in ("TELEGRAM_BOT_TOKEN", "SMTP_HOST"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("EMAIL_TO", "me@example.com")
    monkeypatch.setattr(alerts.requests, "post", fake_post)
    n = alerts.Notifier(History(tmp_path / "h.sqlite"))
    assert n.channels == ["email"]
    n.send("Subject", '<b>£480</b>\n<a href="https://g.co/x?a=1&amp;b=2">Google Flights</a>')
    assert n.sent_to == ["email"]
    assert sent["url"] == alerts.RESEND_API and sent["json"]["to"] == ["me@example.com"]
    assert "Google Flights: https://g.co/x?a=1&b=2" in sent["json"]["text"]
    assert "<br>" in sent["json"]["html"]


def test_dashboard_builds(tmp_path):
    from dashboard import build, sample_history

    db = tmp_path / "s.sqlite"
    sample_history.make(str(db), days=5)
    out = build.build(ROOT / "watches.yaml", db, tmp_path / "index.html", sample_note=True)
    html = out.read_text()
    assert "/*__DATA__*/null" not in html
    data = json.loads(html.split("const DATA = ", 1)[1].split(";\n", 1)[0])
    assert data["sample"] is True and len(data["routes"][0]["points"]) == 10


def test_ranking_puts_direct_and_oneworld_first():
    from scanner import preferences
    from scanner.models import Offer

    cheap = Offer(price=600, airlines=["Korean Air", "Korean Air"], stops=1)
    ow_stop = Offer(price=700, airlines=["Finnair", "Finnair"], stops=1)
    direct_other = Offer(price=900, airlines=["ANA"], stops=0)
    direct_ow = Offer(price=1100, airlines=["British Airways"], stops=0)
    mixed = Offer(price=650, airlines=["Finnair", "Korean Air"], stops=1)
    ranked = preferences.rank([cheap, ow_stop, direct_other, direct_ow, mixed], True, ["ONEWORLD"])
    assert [o.price for o in ranked] == [1100, 900, 700, 600, 650]
    assert preferences.tags(direct_ow, ["ONEWORLD"]) == ["direct", "oneworld"]
    assert preferences.tags(mixed, ["ONEWORLD"]) == []   # only partly oneworld
    assert [o.price for o in preferences.rank([cheap, ow_stop], False, [])] == [600, 700]


def test_summary_lists_options_with_times(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    data = json.loads(FIXTURE.read_text())
    del data["best_flights"][0]          # no direct flight left
    f = tmp_path / "nodirect.json"
    f.write_text(json.dumps(data))
    main.main(["--config", str(ROOT / "watches.yaml"), "--db", str(tmp_path / "h.sqlite"),
               "--sample", str(f), "--summary", "always", "--dry-run"])
    out = capsys.readouterr().out
    assert "• Cheapest direct: no direct flights on these dates" in out
    assert "Thu 14 Oct 09:40 → 13:05 (+1) · 18h25 · LHR→NRT · 1 stop via HEL (2h45) · AY 1332 / AY 73" in out


def test_picks_shortest_layover():
    from scanner import preferences
    from scanner.models import Offer

    a = Offer(price=900, airlines=["X"], stops=1, layover_minutes=[300])
    b = Offer(price=1100, airlines=["Y"], stops=1, layover_minutes=[70])
    d = Offer(price=1500, airlines=["Z"], stops=0)
    p = preferences.picks([a, b, d])
    assert p["cheapest"] is a and p["direct"] is d and p["short_layover"] is b


def test_google_short_airline_names_count_as_oneworld():
    from scanner import preferences
    from scanner.models import Offer

    assert preferences.tags(Offer(price=1, airlines=["JAL"], stops=0), ["ONEWORLD"]) == ["direct", "oneworld"]
    assert not preferences.in_alliance("ANA", "ONEWORLD")


def test_layovers_planes_and_google_history_are_kept(tmp_path):
    data = json.loads(FIXTURE.read_text())
    data["best_flights"][1]["flights"][0]["airplane"] = "Airbus A350"
    r = serpapi.parse(data)
    finnair = r.cheapest
    assert finnair.layover_minutes == [165] and "via HEL (2h45)" in finnair.stops_text
    assert finnair.aircraft == ["Airbus A350"]
    assert r.google_price_points[0] == [1765000000, 820]
    h = History(tmp_path / "h.sqlite")
    h.record("w", r, "GBP", dt.datetime(2027, 1, 5, tzinfo=dt.timezone.utc))
    row = h.db.execute("SELECT google_history_json FROM searches").fetchone()
    assert json.loads(row[0])[-1] == [1765345600, 812]


def test_old_history_file_is_upgraded(tmp_path):
    import sqlite3
    db = tmp_path / "old.sqlite"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE searches (id INTEGER PRIMARY KEY, watch_id TEXT NOT NULL, searched_at TEXT NOT NULL,"
                " source TEXT NOT NULL, cheapest INTEGER, currency TEXT, google_lowest INTEGER, google_typical_low INTEGER,"
                " google_typical_high INTEGER, google_price_level TEXT, offers_json TEXT)")
    con.commit(); con.close()
    h = History(db)
    cols = {r[1] for r in h.db.execute("PRAGMA table_info(searches)")}
    assert "google_history_json" in cols


def test_dashboard_option_links_use_no_searches():
    from dashboard import links
    from scanner.models import Offer

    settings, watches = config.load(ROOT / "watches.yaml")
    o = Offer(price=1480, airlines=["British Airways"], from_airport="LHR", to_airport="HND", stops=0, flight_numbers=["BA 5"])
    assert links.airline_codes(o) == ["BA"]
    url = links.google_flights_link(watches[0], o, "GBP")
    assert url.startswith("https://www.google.com/travel/flights/search?tfs=") and "curr=GBP" in url
