"""Prices from Google Flights through SerpApi (https://serpapi.com/google-flights-api)."""
from __future__ import annotations

import os

import requests

from ..config import Settings, Watch
from ..models import Offer, SearchResult, SourceError

URL = "https://serpapi.com/search.json"
CABIN_CODES = {"economy": 1, "premium_economy": 2, "business": 3, "first": 4}
# SerpApi "stops": 0 any, 1 nonstop only, 2 one stop or fewer, 3 two stops or fewer
STOPS_CODES = {None: 0, 0: 1, 1: 2, 2: 3}
# Google says "no results" this way; it isn't a failure of the source
NO_RESULTS_HINTS = ("hasn't returned any results", "no results")


def build_params(watch: Watch, settings: Settings, api_key: str) -> dict:
    params = {
        "engine": "google_flights",
        "departure_id": ",".join(watch.origin),
        "arrival_id": ",".join(watch.destination),
        "outbound_date": watch.depart.isoformat(),
        "type": 1 if watch.return_date else 2,
        "travel_class": CABIN_CODES[watch.cabin],
        "adults": watch.adults,
        "currency": settings.currency,
        "gl": settings.country,
        "hl": "en",
        "api_key": api_key,
    }
    if watch.return_date:
        params["return_date"] = watch.return_date.isoformat()
    if watch.airlines:
        params["include_airlines"] = ",".join(watch.airlines)
    stops = STOPS_CODES.get(watch.max_stops, 0)
    if stops:
        params["stops"] = stops
    return params


def _offer(item: dict) -> Offer | None:
    price = item.get("price")
    legs = item.get("flights") or []
    if not isinstance(price, (int, float)) or not legs:
        return None
    first, last = legs[0], legs[-1]
    return Offer(
        price=int(round(price)),
        airlines=[leg.get("airline", "") for leg in legs if leg.get("airline")],
        depart_time=(first.get("departure_airport") or {}).get("time", ""),
        arrive_time=(last.get("arrival_airport") or {}).get("time", ""),
        from_airport=(first.get("departure_airport") or {}).get("id", ""),
        to_airport=(last.get("arrival_airport") or {}).get("id", ""),
        stops=len(item.get("layovers") or []),
        stop_airports=[lay.get("id", "") for lay in item.get("layovers") or [] if lay.get("id")],
        flight_numbers=[leg.get("flight_number", "") for leg in legs if leg.get("flight_number")],
        layover_minutes=[int(lay.get("duration") or 0) for lay in item.get("layovers") or [] if lay.get("id")],
        aircraft=[leg.get("airplane", "") for leg in legs if leg.get("airplane")],
        duration_minutes=int(item.get("total_duration") or 0),
    )


def parse(data: dict) -> SearchResult:
    """Turn SerpApi's JSON into our SearchResult."""
    result = SearchResult(source="serpapi")
    result.search_url = (data.get("search_metadata") or {}).get("google_flights_url", "")
    for item in (data.get("best_flights") or []) + (data.get("other_flights") or []):
        offer = _offer(item)
        if offer:
            result.offers.append(offer)

    insights = data.get("price_insights") or {}
    result.google_lowest = insights.get("lowest_price")
    typical = insights.get("typical_price_range") or []
    if len(typical) == 2:
        result.google_typical_low, result.google_typical_high = typical
    result.google_price_level = insights.get("price_level")
    result.google_price_points = [
        [int(p[0]), int(p[1])] for p in insights.get("price_history") or [] if isinstance(p, list) and len(p) == 2
    ]
    result.google_price_history = [p[1] for p in result.google_price_points]
    return result


def search(watch: Watch, settings: Settings) -> SearchResult:
    api_key = os.environ.get("SERPAPI_KEY", "").strip()
    if not api_key:
        raise SourceError("SERPAPI_KEY is not set (add it in GitHub: Settings → Secrets → Actions)")
    try:
        resp = requests.get(URL, params=build_params(watch, settings, api_key), timeout=90)
    except requests.RequestException as exc:
        raise SourceError(f"Could not reach SerpApi: {exc.__class__.__name__}") from None

    try:
        data = resp.json()
    except ValueError:
        raise SourceError(f"SerpApi sent an unreadable reply (HTTP {resp.status_code})") from None

    error = data.get("error")
    if error:
        if any(h in error.lower() for h in NO_RESULTS_HINTS):
            return SearchResult(source="serpapi")
        # Never echo the key back into logs
        raise SourceError(f"SerpApi error (HTTP {resp.status_code}): {error.replace(api_key, '***')}")
    if resp.status_code != 200:
        raise SourceError(f"SerpApi returned HTTP {resp.status_code}")
    return parse(data)
