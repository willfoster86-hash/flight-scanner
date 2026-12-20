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


def acceptable(offer: Offer, rule) -> bool:
    """True when the option matches your 'flights I'd take' rule."""
    if rule is None:
        return True
    if rule.direct and offer.stops != 0:
        return False
    if rule.alliances and not any(offer_alliance(offer, a) for a in rule.alliances):
        return False
    if rule.max_stops is not None and offer.stops > rule.max_stops:
        return False
    if rule.max_hours and offer.duration_minutes and offer.duration_minutes > rule.max_hours * 60:
        return False
    return True


def best_to_take(offers: list[Offer], rule) -> Offer | None:
    ok = [o for o in offers if acceptable(o, rule)]
    return min(ok, key=lambda o: o.price) if ok else None


def picks(offers: list[Offer]) -> dict[str, Offer]:
    """Cheapest overall, cheapest direct, and the connecting flight with the shortest layover."""
    out = {}
    if offers:
        out["cheapest"] = min(offers, key=lambda o: o.price)
    direct = [o for o in offers if o.stops == 0]
    if direct:
        out["direct"] = min(direct, key=lambda o: o.price)
    connecting = [o for o in offers if o.stops > 0]
    if connecting:
        def wait(o: Offer) -> int:
            # Total time on the ground; fall back to journey time when layovers weren't saved
            return sum(o.layover_minutes) if o.layover_minutes else o.duration_minutes
        out["short_layover"] = min(connecting, key=lambda o: (wait(o), o.price))
    return out
