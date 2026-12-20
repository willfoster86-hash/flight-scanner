"""Runs one check of every route in watches.yaml.

    python -m scanner.main                 normal run (what GitHub runs)
    python -m scanner.main --dry-run       print messages instead of sending them
    python -m scanner.main --sample FILE   use a saved SerpApi reply instead of searching
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from . import config, deals, preferences, sources
from .alerts import Notifier, esc
from .history import History
from .models import Offer, SearchResult, SourceError
from .sources import serpapi

SYMBOLS = {"GBP": "£", "EUR": "€", "USD": "$", "JPY": "¥"}


@dataclass
class RouteOutcome:
    watch: config.Watch
    result: SearchResult | None = None
    verdict: deals.Verdict | None = None
    previous: int | None = None      # yesterday's price of the flights you'd take (or cheapest overall)
    lowest: int | None = None
    problem: str | None = None
    watched: Offer | None = None     # cheapest flight you'd take, or cheapest overall if no rule
    previous_overall: int | None = None


def money(amount, sym: str) -> str:
    return f"{sym}{amount:,.0f}"


def link(url: str, text: str) -> str:
    return f'<a href="{esc(url).replace(chr(34), "&quot;")}">{esc(text)}</a>' if url else ""


def when(text: str) -> str:
    """'2027-10-14 19:35' -> 'Thu 14 Oct 19:35'."""
    try:
        t = dt.datetime.strptime(text, "%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return text or "?"
    return t.strftime("%a %d %b %H:%M")


def times(o) -> str:
    """'Thu 14 Oct 19:35 → 14:00 (+1)'."""
    try:
        d = dt.datetime.strptime(o.depart_time, "%Y-%m-%d %H:%M")
        a = dt.datetime.strptime(o.arrive_time, "%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return when(o.depart_time)
    days = (a.date() - d.date()).days
    return f"{when(o.depart_time)} → {a:%H:%M}" + (f" (+{days})" if days else "")


def option_detail(o: Offer, sym: str, w: config.Watch) -> list[str]:
    airline = " + ".join(dict.fromkeys(o.airlines)) or "Unknown airline"
    tag = preferences.tags(o, w.prefer_alliances)
    tag_text = f" · ✓ {esc(', '.join(tag))}" if tag else ""
    detail = [times(o), o.duration_text, f"{o.from_airport}→{o.to_airport}" if o.from_airport else "",
              o.stops_text if o.stops else ""]
    if o.flight_numbers:
        detail.append(" / ".join(o.flight_numbers))
    return [f"<b>{money(o.price, sym)}</b> {esc(airline)}{tag_text}", esc(" · ".join(x for x in detail if x))]


def option_lines(w: config.Watch, r: SearchResult, sym: str, previous_cheapest: int | None = None) -> list[str]:
    """Three picks per trip: cheapest overall, cheapest direct, shortest layover."""
    picks = preferences.picks(r.offers)
    labels = {"cheapest": "Cheapest", "direct": "Cheapest direct", "short_layover": "Shortest layover"}
    missing = {"direct": "no direct flights on these dates", "short_layover": "no flights with a stop"}
    lines = []
    for key, label in labels.items():
        o = picks.get(key)
        if o is None:
            lines.append(f"• {label}: {missing.get(key, 'none')}")
            continue
        head, detail = option_detail(o, sym, w)
        if key == "cheapest" and previous_cheapest is not None and o.price != previous_cheapest:
            diff = o.price - previous_cheapest
            head += f" ({'▲' if diff > 0 else '▼'}{money(abs(diff), sym)} since yesterday)"
        lines.append(f"• {label}: {head}")
        lines.append("    " + detail)
    lines.append("<i>Times are the outbound flight, local time. Return times are on Google Flights.</i>")
    return lines


def google_line(r: SearchResult, sym: str) -> str:
    if r.google_typical_low and r.google_typical_high:
        level = f", and today's price is <b>{esc(r.google_price_level)}</b>" if r.google_price_level else ""
        return f"Google says the usual price is {money(r.google_typical_low, sym)}–{money(r.google_typical_high, sym)}{level}"
    return ""


def deal_message(o: RouteOutcome, sym: str, dashboard_url: str = "") -> tuple[str, str]:
    w, r, v = o.watch, o.result, o.verdict
    best = o.watched
    trip = "return" if w.return_date else "one way"
    kind = f" ({esc(w.take.describe())})" if w.take else ""
    lines = [
        f"✈️ <b>Deal: {esc(w.name)}</b>",
        f"<b>{money(best.price, sym)}</b> {trip}, {esc(w.cabin.replace('_', ' '))}{kind}",
        "Why: " + esc("; ".join(v.reasons)),
        "Flight: " + esc(best.describe()),
        "Outbound: " + esc(times(best)),
        "Dates: " + esc(w.dates_text),
    ]
    g = google_line(r, sym)
    if g:
        lines.append(g)
    if r.search_url:
        lines.append(link(r.search_url, "Open in Google Flights to book"))
    if dashboard_url:
        lines.append(link(dashboard_url, "See the price chart on your dashboard"))
    return f"Flight deal: {w.name} {money(best.price, sym)}", "\n".join(lines)


def summary_message(outcomes: list[RouteOutcome], sym: str, today: dt.date, used: int, limit: int,
                    dashboard_url: str = "") -> tuple[str, str]:
    lines = [f"☀️ <b>Flight prices, {today.strftime('%a %d %b')}</b>"]
    if dashboard_url:
        lines.append(link(dashboard_url, "Open your dashboard for charts and all options"))
    for o in outcomes:
        w = o.watch
        lines.append("")
        lines.append(f"<b>{esc(w.name)}</b> ({esc(w.dates_text)})")
        cheapest = o.result.cheapest if o.result else None
        if o.problem or not cheapest:
            lines.append(esc(o.problem or "No flights found today."))
            continue

        def change(now_price, before):
            if before is None:
                return ""
            diff = now_price - before
            return " (no change)" if diff == 0 else f" ({'▲' if diff > 0 else '▼'}{money(abs(diff), sym)} since yesterday)"

        best = o.watched
        if w.take:
            label = f"Flights you'd take ({esc(w.take.describe())})"
            if best:
                lines.append(f"{label}: <b>{money(best.price, sym)}</b>{change(best.price, o.previous)}")
            else:
                lines.append(f"{label}: none found on these dates")
        elif best:
            lines.append(f"Cheapest today: <b>{money(best.price, sym)}</b>{change(best.price, o.previous)}")
        extra = []
        if o.lowest is not None:
            extra.append(f"Lowest seen: {money(o.lowest, sym)}")
        if w.target_price:
            if best:
                gap = best.price - w.target_price
                extra.append(f"Target: {money(w.target_price, sym)}" + (f" ({money(gap, sym)} to go)" if gap > 0 else " ✅"))
            else:
                extra.append(f"Target: {money(w.target_price, sym)}")
        if extra:
            lines.append(" · ".join(extra))
        g = google_line(o.result, sym)
        if g:
            lines.append(g)
        options = option_lines(w, o.result, sym, o.previous_overall)
        if options:
            lines.append("")
            lines.extend(options)
        if o.result.search_url:
            lines.append(link(o.result.search_url, "See all options on Google Flights"))
    lines.append("")
    lines.append(f"<i>SerpApi searches this month: {used} of {limit}</i>")
    return f"Flight prices {today.strftime('%d %b')}", "\n".join(lines)


def run(args) -> int:
    settings, watches = config.load(args.config)
    tz = ZoneInfo(settings.timezone)
    now = dt.datetime.now(dt.timezone.utc)
    today = now.astimezone(tz).date()
    start_of_today = dt.datetime.combine(today, dt.time(), tz)
    sym = SYMBOLS.get(settings.currency, settings.currency + " ")

    history = History(args.db)
    notifier = Notifier(history, dry_run=args.dry_run)
    print(f"Alerts go to: {', '.join(notifier.channels) or 'nowhere yet (no Telegram or email secrets set)'}")

    outcomes: list[RouteOutcome] = []
    failures = attempted = 0
    for w in watches:
        if not w.enabled:
            continue
        o = RouteOutcome(w)
        outcomes.append(o)
        if w.depart < today:
            o.problem = "Departure date has passed; update or remove this route in watches.yaml."
            continue

        attempted += 1
        # Get prices: saved sample, main source, then backup source
        result = None
        if args.sample:
            with open(args.sample) as fh:
                result = serpapi.parse(json.load(fh))
            result.source = "sample"
        else:
            order = [args.source or settings.source]
            if settings.backup_source and settings.backup_source not in order:
                order.append(settings.backup_source)
            for name in order:
                if name in sources.METERED:
                    used = history.metered_searches_in_month(sources.METERED, now)
                    if used >= settings.monthly_search_limit:
                        print(f"{w.name}: skipping {name}, monthly limit of {settings.monthly_search_limit} reached")
                        continue
                try:
                    print(f"{w.name}: searching with {name}...")
                    result = sources.get(name)(w, settings)
                    break
                except SourceError as exc:
                    print(f"{w.name}: {name} failed: {exc}")
        if result is None:
            o.problem = "Couldn't get prices this time (see the GitHub run log)."
            failures += 1
            continue

        o.result = result
        column = "take_cheapest" if w.take else "cheapest"
        o.watched = preferences.best_to_take(result.offers, w.take) if w.take else result.cheapest
        o.previous = history.latest_before(w.id, start_of_today, column)
        o.previous_overall = history.latest_before(w.id, start_of_today)
        own_30d = history.prices_since(w.id, now - dt.timedelta(days=30), column)
        if result.source != "sample":
            history.record(w.id, result, settings.currency, now, take=o.watched if w.take else None)
        o.lowest = history.lowest_ever(w.id, column)
        if result.source == "sample" and o.watched:
            o.lowest = min(x for x in (o.lowest, o.watched.price) if x is not None)

        if not result.cheapest:
            print(f"{w.name}: no flights found")
            continue
        print(f"{w.name}: cheapest {money(result.cheapest.price, sym)} — {result.cheapest.describe()} ({len(result.offers)} options)")
        if w.take:
            print(f"{w.name}: flights you'd take ({w.take.describe()}): "
                  + (f"{money(o.watched.price, sym)} — {o.watched.describe()}" if o.watched else "none found"))
        best = o.watched
        if not best:
            continue

        o.verdict = deals.evaluate(
            price=best.price,
            target=w.target_price,
            drop_percent=w.drop_percent,
            own_prices_30d=own_30d,
            # Google's history is for the cheapest overall, so only use it when there is no 'take' rule
            google_history=[] if w.take else result.google_price_history,
            last_alert_price=history.last_alert_price(w.id),
            currency_symbol=sym,
        )
        if o.verdict.should_alert:
            notifier.send(*deal_message(o, sym, settings.dashboard_url))
            if not args.dry_run and result.source != "sample":
                history.set_alert(w.id, best.price, now)
        elif not o.verdict.is_deal and result.source != "sample":
            history.clear_alert(w.id)   # price went back up, so a later dip alerts again

    # Daily summary with the morning check (or whenever asked for)
    used = history.metered_searches_in_month(sources.METERED, now)
    local_hour = now.astimezone(tz).hour
    already = history.get_meta("last_summary_date") == today.isoformat()
    want = args.summary == "always" or (
        args.summary == "auto" and settings.daily_summary and local_hour < 12 and not already
    )
    if want and outcomes:
        notifier.send(*summary_message(outcomes, sym, today, used, settings.monthly_search_limit, settings.dashboard_url))
        if not args.dry_run:
            history.set_meta("last_summary_date", today.isoformat())

    history.close()
    if notifier.sent_to:
        print(f"Sent messages to: {', '.join(sorted(set(notifier.sent_to)))}")
    # Show the GitHub run as failed only if every search failed
    return 1 if attempted and failures == attempted else 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Check flight prices for every route in watches.yaml")
    p.add_argument("--config", default="watches.yaml")
    p.add_argument("--db", default="data/history.sqlite")
    p.add_argument("--dry-run", action="store_true", help="print messages instead of sending them")
    p.add_argument("--summary", choices=["auto", "always", "never"], default="auto")
    p.add_argument("--source", help="use this price source instead of the one in watches.yaml")
    p.add_argument("--sample", help="use a saved SerpApi JSON reply instead of searching (for testing)")
    try:
        return run(p.parse_args(argv))
    except config.ConfigError as exc:
        print(f"There is a problem in watches.yaml: {exc}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
