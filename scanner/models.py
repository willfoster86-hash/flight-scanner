"""Shared shapes of data, so every price source returns the same thing."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Offer:
    """One flight option with its total price."""

    price: int
    airlines: list[str]
    depart_time: str = ""      # e.g. "2027-10-14 11:35"
    arrive_time: str = ""
    from_airport: str = ""
    to_airport: str = ""
    stops: int = 0
    duration_minutes: int = 0

    def describe(self) -> str:
        airline = " + ".join(dict.fromkeys(self.airlines)) or "Unknown airline"
        stops = "direct" if self.stops == 0 else f"{self.stops} stop" + ("s" if self.stops > 1 else "")
        hours, mins = divmod(self.duration_minutes, 60)
        dur = f", {hours}h{mins:02d}" if self.duration_minutes else ""
        route = f" {self.from_airport}→{self.to_airport}" if self.from_airport else ""
        return f"{airline}{route}, {stops}{dur}"


@dataclass
class SearchResult:
    source: str
    offers: list[Offer] = field(default_factory=list)
    search_url: str = ""
    # Google's own view of the route, when the source provides it
    google_lowest: int | None = None
    google_typical_low: int | None = None
    google_typical_high: int | None = None
    google_price_level: str | None = None          # "low", "typical", "high"
    google_price_history: list[int] = field(default_factory=list)  # recent daily prices

    @property
    def cheapest(self) -> Offer | None:
        return min(self.offers, key=lambda o: o.price) if self.offers else None


class SourceError(Exception):
    """A price source failed (network, quota, bad key...)."""
