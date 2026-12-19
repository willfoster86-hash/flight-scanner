"""Ranks flight options by what you prefer: direct flights and favourite alliances first."""
from __future__ import annotations

from .models import Offer

# Member airlines as Google Flights names them (checked Dec 2026, oneworld.com),
# plus their regional affiliates. Google sometimes uses short names (e.g. "JAL").
ALLIANCES = {
    "ONEWORLD": {
        "Alaska", "Horizon", "Hawaiian", "American", "British Airways", "BA CityFlyer", "BA Euroflyer",
        "Cathay Pacific", "Fiji Airways", "Finnair", "Iberia", "Air Nostrum", "Japan Airlines", "J-Air",
        "Japan Transocean Air", "JAL", "Malaysia Airlines", "MASwings", "Oman Air", "Qantas", "QantasLink",
        "Qatar Airways", "Royal Air Maroc", "Royal Jordanian", "SriLankan",
    },
}


def in_alliance(airline: str, alliance: str) -> bool:
    members = ALLIANCES.get(alliance.upper().replace(" ", "_"), set())
    return any(airline.lower().startswith(m.lower()) for m in members)


def offer_alliance(offer: Offer, alliance: str) -> bool:
    """True when every flight in the journey is flown by that alliance."""
    return bool(offer.airlines) and all(in_alliance(a, alliance) for a in offer.airlines)


def tags(offer: Offer, alliances: list[str]) -> list[str]:
    out = []
    if offer.stops == 0:
        out.append("direct")
    for a in alliances:
        if offer_alliance(offer, a):
            out.append(a.lower().replace("_", " "))
    return out


def rank(offers: list[Offer], prefer_direct: bool, alliances: list[str]) -> list[Offer]:
    """Preferred options first (direct + alliance, then direct, then alliance), cheapest first within each."""

    def key(o: Offer):
        direct = prefer_direct and o.stops == 0
        allied = any(offer_alliance(o, a) for a in alliances)
        return (-(2 * direct + allied), o.price, o.duration_minutes)

    # One entry per identical journey (Google sometimes lists the same flights twice)
    seen, unique = set(), []
    for o in sorted(offers, key=key):
        sig = (tuple(o.flight_numbers) or (o.depart_time, o.arrive_time, tuple(o.airlines)), o.price)
        if sig not in seen:
            seen.add(sig)
            unique.append(o)
    return unique
