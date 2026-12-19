"""Backup source: reads Google Flights directly with the fast-flights library.

Free and needs no key, but Google can change its page and break it, and it
cannot filter by alliance. Only used when the main source fails.
"""
from __future__ import annotations

from ..config import Settings, Watch
from ..models import Offer, SearchResult, SourceError

SEATS = {"economy": "economy", "premium_economy": "premium-economy", "business": "business", "first": "first"}
ALLIANCES = {"ONEWORLD", "SKYTEAM", "STAR_ALLIANCE"}


def search(watch: Watch, settings: Settings) -> SearchResult:
    try:
        import fast_flights as ff
    except ImportError:
        raise SourceError("fast-flights is not installed") from None

    airlines = [a for a in watch.airlines if a not in ALLIANCES] or None
    result = SearchResult(source="fast_flights")
    # The library takes one airport pair at a time, so try each combination.
    for origin in watch.origin:
        for dest in watch.destination:
            legs = [ff.FlightQuery(date=watch.depart.isoformat(), from_airport=origin, to_airport=dest, airlines=airlines)]
            if watch.return_date:
                legs.append(ff.FlightQuery(date=watch.return_date.isoformat(), from_airport=dest, to_airport=origin, airlines=airlines))
            query = ff.create_query(
                flights=legs,
                seat=SEATS[watch.cabin],
                trip="round-trip" if watch.return_date else "one-way",
                passengers=ff.Passengers(adults=watch.adults),
                currency=settings.currency,
                language="en",
                max_stops=watch.max_stops,
            )
            try:
                found = ff.get_flights(query)
            except Exception as exc:  # the scraper can fail in many ways
                raise SourceError(f"fast-flights failed: {exc.__class__.__name__}: {exc}") from None
            for f in found or []:
                if not f.price or not f.flights:
                    continue
                first, last = f.flights[0], f.flights[-1]
                y, m, d = first.departure.date
                hh, mm = first.departure.time
                ay, am, ad = last.arrival.date
                ah, amin = last.arrival.time
                result.offers.append(
                    Offer(
                        price=int(f.price),
                        airlines=list(f.airlines),
                        depart_time=f"{y:04d}-{m:02d}-{d:02d} {hh:02d}:{mm:02d}",
                        arrive_time=f"{ay:04d}-{am:02d}-{ad:02d} {ah:02d}:{amin:02d}",
                        from_airport=first.from_airport.code,
                        to_airport=last.to_airport.code,
                        stops=max(len(f.flights) - 1, 0),
                        stop_airports=[leg.to_airport.code for leg in f.flights[:-1]],
                        aircraft=[leg.plane_type for leg in f.flights if leg.plane_type],
                        duration_minutes=sum(leg.duration for leg in f.flights),
                    )
                )
            if not result.search_url:
                result.search_url = query.url()
    return result
