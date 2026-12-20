"""Reads watches.yaml and checks it makes sense."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path

import yaml

CABINS = {"economy", "premium_economy", "business", "first"}


class ConfigError(Exception):
    pass


@dataclass
class TakeRule:
    """Which flights you'd actually take. Alerts and the target price use the cheapest of these."""

    direct: bool = False
    alliances: list[str] = field(default_factory=list)
    max_stops: int | None = None
    max_hours: float | None = None

    def describe(self) -> str:
        parts = []
        if self.direct:
            parts.append("direct")
        parts += [a.lower().replace("_", " ") for a in self.alliances]
        if self.max_stops is not None and not self.direct:
            parts.append(f"up to {self.max_stops} stop" + ("s" if self.max_stops != 1 else ""))
        if self.max_hours:
            parts.append(f"under {self.max_hours:g}h")
        return ", ".join(parts) or "any flight"


@dataclass
class Watch:
    name: str
    origin: list[str]
    destination: list[str]
    depart: dt.date
    return_date: dt.date | None
    target_price: int | None
    cabin: str = "economy"
    adults: int = 1
    airlines: list[str] = field(default_factory=list)
    max_stops: int | None = None
    drop_percent: float = 20.0
    enabled: bool = True
    prefer_direct: bool = True
    prefer_alliances: list[str] = field(default_factory=list)
    summary_options: int = 5
    take: TakeRule | None = None

    @property
    def id(self) -> str:
        """Stable key used in the price history."""
        ret = self.return_date.isoformat() if self.return_date else "oneway"
        parts = [",".join(self.origin), ",".join(self.destination), self.depart.isoformat(), ret, self.cabin]
        if self.airlines:
            parts.append("+".join(self.airlines))
        return "|".join(parts)

    @property
    def dates_text(self) -> str:
        fmt = "%d %b %Y"
        if self.return_date:
            return f"{self.depart.strftime(fmt)} – {self.return_date.strftime(fmt)}"
        return f"{self.depart.strftime(fmt)}, one way"


@dataclass
class Settings:
    currency: str = "GBP"
    country: str = "uk"
    timezone: str = "Europe/London"
    daily_summary: bool = True
    monthly_search_limit: int = 200
    source: str = "serpapi"
    backup_source: str | None = "fast_flights"
    dashboard_url: str = ""


def _codes(value, field_name: str, watch_name: str) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [v for v in value.replace(",", " ").split()]
    if not isinstance(value, list):
        raise ConfigError(f"'{watch_name}': {field_name} should be a code or a list of codes")
    return [str(v).strip().upper() for v in value if str(v).strip()]


def _date(value, field_name: str, watch_name: str) -> dt.date:
    if isinstance(value, dt.date):
        return value
    try:
        return dt.date.fromisoformat(str(value))
    except ValueError:
        raise ConfigError(f"'{watch_name}': {field_name} must look like 2027-10-14, got {value!r}")


def _take(raw, name: str) -> TakeRule | None:
    if not raw:
        return None
    if not isinstance(raw, dict):
        raise ConfigError(f"'{name}': 'take' should list rules such as direct: true")
    stops = raw.get("max_stops")
    hours = raw.get("max_hours")
    return TakeRule(
        direct=bool(raw.get("direct", False)),
        alliances=[a.replace(" ", "_") for a in _codes(raw.get("alliance"), "take: alliance", name)],
        max_stops=None if stops in (None, "any", "") else int(stops),
        max_hours=None if hours in (None, "") else float(hours),
    )


def load(path: str | Path = "watches.yaml") -> tuple[Settings, list[Watch]]:
    raw = yaml.safe_load(Path(path).read_text()) or {}
    s = raw.get("settings") or {}
    settings = Settings(
        currency=str(s.get("currency", "GBP")).upper(),
        country=str(s.get("country", "uk")).lower(),
        timezone=s.get("timezone", "Europe/London"),
        daily_summary=bool(s.get("daily_summary", True)),
        monthly_search_limit=int(s.get("monthly_search_limit", 200)),
        source=s.get("source", "serpapi"),
        backup_source=s.get("backup_source") or None,
        dashboard_url=str(s.get("dashboard_url") or ""),
    )

    watches = []
    for i, w in enumerate(raw.get("watches") or [], start=1):
        name = str(w.get("name") or f"Route {i}")
        origin = _codes(w.get("from"), "from", name)
        dest = _codes(w.get("to"), "to", name)
        if not origin or not dest:
            raise ConfigError(f"'{name}': needs both 'from' and 'to' airport codes")
        depart = _date(w.get("depart"), "depart", name)
        ret = _date(w["return"], "return", name) if w.get("return") else None
        if ret and ret < depart:
            raise ConfigError(f"'{name}': return date is before the departure date")
        cabin = str(w.get("cabin", "economy")).lower().replace(" ", "_").replace("-", "_")
        if cabin not in CABINS:
            raise ConfigError(f"'{name}': cabin must be one of {', '.join(sorted(CABINS))}")
        stops = w.get("max_stops", "any")
        max_stops = None if stops in (None, "any", "") else int(stops)
        target = w.get("target_price")
        watches.append(
            Watch(
                name=name,
                origin=origin,
                destination=dest,
                depart=depart,
                return_date=ret,
                target_price=int(target) if target not in (None, "") else None,
                cabin=cabin,
                adults=int(w.get("adults", 1)),
                airlines=_codes(w.get("airlines"), "airlines", name),
                max_stops=max_stops,
                drop_percent=float(w.get("drop_percent", 20)),
                enabled=bool(w.get("enabled", True)),
                prefer_direct=bool(w.get("prefer_direct", True)),
                prefer_alliances=[a.replace(" ", "_") for a in _codes(w.get("prefer_alliance"), "prefer_alliance", name)],
                summary_options=int(w.get("summary_options", 5)),
                take=_take(w.get("take"), name),
            )
        )
    return settings, watches
