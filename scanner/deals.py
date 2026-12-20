"""Decides whether a price is worth telling you about."""
from __future__ import annotations

from dataclasses import dataclass

# How many of our own price checks we need before trusting our own average.
MIN_OWN_POINTS = 4


@dataclass
class Verdict:
    is_deal: bool
    should_alert: bool
    reasons: list[str]
    average: float | None = None
    average_source: str | None = None   # "our checks" or "Google"


def average_price(own_prices: list[int], google_history: list[int]) -> tuple[float | None, str | None]:
    """30-day average: our own checks if we have enough, otherwise Google's recent history."""
    if len(own_prices) >= MIN_OWN_POINTS:
        return sum(own_prices) / len(own_prices), "our checks"
    recent = google_history[-30:]
    if len(recent) >= MIN_OWN_POINTS:
        return sum(recent) / len(recent), "Google"
    return None, None


def evaluate(
    price: int,
    target: int | None,
    drop_percent: float,
    own_prices_30d: list[int],
    google_history: list[int],
    last_alert_price: int | None,
    currency_symbol: str = "£",
) -> Verdict:
    reasons = []
    if target is not None and price <= target:
        reasons.append(f"at or below your target of {currency_symbol}{target:,}")

    avg, avg_source = average_price(own_prices_30d, google_history)
    if avg and drop_percent > 0 and price <= avg * (1 - drop_percent / 100):
        pct = round((1 - price / avg) * 100)
        reasons.append(f"{pct}% under the 30-day average of {currency_symbol}{avg:,.0f} ({avg_source})")

    is_deal = bool(reasons)
    # Only alert again if the price has dropped further since the last alert.
    should_alert = is_deal and (last_alert_price is None or price < last_alert_price)
    return Verdict(is_deal, should_alert, reasons, avg, avg_source)
