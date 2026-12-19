"""Google Flights links for one option. Built locally: they use no SerpApi searches."""
from __future__ import annotations

from scanner.config import Watch
from scanner.models import Offer

SEATS = {"economy": "economy", "premium_economy": "premium-economy", "business": "business", "first": "first"}


def airline_codes(offer: Offer) -> list[str]:
    """'BA 5' -> 'BA'. Google Flights filters by these two-letter codes."""
    codes = []
    for number in offer.flight_numbers:
        code = number.split()[0] if " " in number else number[:2]
        if code and code not in codes:
            codes.append(code)
    return codes


def google_flights_link(watch: Watch, offer: Offer, currency: str) -> str:
    """Opens Google Flights on your dates, showing only this option's airline(s) and number of stops."""
    try:
        import fast_flights as ff
    except ImportError:
        return ""
    origin = offer.from_airport or watch.origin[0]
    dest = offer.to_airport or watch.destination[0]
    airlines = airline_codes(offer) or None
    legs = [ff.FlightQuery(date=watch.depart.isoformat(), from_airport=origin, to_airport=dest, airlines=airlines)]
    if watch.return_date:
        legs.append(ff.FlightQuery(date=watch.return_date.isoformat(), from_airport=dest, to_airport=origin, airlines=airlines))
    query = ff.create_query(
        flights=legs,
        seat=SEATS.get(watch.cabin, "economy"),
        trip="round-trip" if watch.return_date else "one-way",
        passengers=ff.Passengers(adults=watch.adults),
        currency=currency,
        language="en",
        max_stops=offer.stops,
    )
    return query.url()
