"""Price sources. Each one has a search(watch, settings) -> SearchResult function."""
from __future__ import annotations

from . import fast_flights, serpapi

SOURCES = {
    "serpapi": serpapi.search,
    "fast_flights": fast_flights.search,
}

# Sources that use up the SerpApi monthly allowance
METERED = {"serpapi"}


def get(name: str):
    try:
        return SOURCES[name]
    except KeyError:
        raise ValueError(f"Unknown price source '{name}'. Choose from: {', '.join(SOURCES)}")
