"""Small asynchronous client for the EFA rapidJSON interface.

This module deliberately does not import anything from Home Assistant so the
parsing logic can be unit tested on its own.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import logging
from typing import Any

import aiohttp

_LOGGER = logging.getLogger(__name__)

REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=20)

# EFA product classes -> transport names understood by the Departures Card
# (names follow the Transitous / MOTIS mode names).
_PRODUCT_CLASS_TO_TRANSPORT = {
    1: "SUBURBAN",
    2: "SUBWAY",
    3: "TRAM",
    4: "TRAM",
    5: "BUS",
    6: "BUS",
    7: "BUS",
    8: "FUNICULAR",
    9: "FERRY",
    10: "BUS",
}
_LONG_DISTANCE_PREFIXES = ("ICE", "IC", "EC", "TGV", "RJ", "RJX", "NJ")


class EfaError(Exception):
    """Base error of the EFA client."""


class EfaConnectionError(EfaError):
    """The EFA service could not be reached or answered with an error."""


class EfaDataError(EfaError):
    """The EFA service answered with something unexpected."""


@dataclass(frozen=True)
class Stop:
    """A stop returned by the stop finder."""

    stop_id: str
    name: str
    latitude: float | None = None
    longitude: float | None = None


@dataclass
class Departure:
    """A single departure at a stop."""

    line: str
    line_id: str
    direction: str
    transport: str
    planned: datetime
    estimated: datetime | None = None
    cancelled: bool = False
    trip_id: str = ""
    scheduled_track: str | None = None
    track: str | None = None
    alerts: list[dict[str, str]] = field(default_factory=list)

    @property
    def effective(self) -> datetime:
        """Real-time departure if known, otherwise the planned one."""
        return self.estimated or self.planned

    @property
    def delay(self) -> int | None:
        """Delay in minutes, None when there is no real-time data."""
        if self.estimated is None:
            return None
        return round((self.estimated - self.planned).total_seconds() / 60)

    @property
    def connection_key(self) -> str:
        """Key identifying one line in one direction."""
        return make_connection_key(self.line, self.direction)


def make_connection_key(line: str, direction: str) -> str:
    """Build the stable key used to store a selected connection."""
    return f"{line}|{direction}"


def normalize_endpoint(url: str) -> str:
    """Return the endpoint base URL with exactly one trailing slash."""
    url = url.strip()
    for suffix in ("XML_DM_REQUEST", "XML_STOPFINDER_REQUEST", "XML_SYSTEMINFO_REQUEST"):
        if url.rstrip("/").endswith(suffix):
            url = url.rstrip("/")[: -len(suffix)]
    return url.rstrip("/") + "/"


def parse_time(value: Any) -> datetime | None:
    """Parse an EFA timestamp (ISO 8601, normally with a trailing Z)."""
    if not value or not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _transport_for(transportation: dict[str, Any]) -> str:
    product = transportation.get("product") or {}
    product_class = product.get("class")
    if product_class == 0:
        label = str(transportation.get("name") or transportation.get("number") or "")
        if label.upper().startswith(_LONG_DISTANCE_PREFIXES):
            return "LONG_DISTANCE"
        return "REGIONAL_RAIL"
    return _PRODUCT_CLASS_TO_TRANSPORT.get(product_class, "BUS")


def _line_name(transportation: dict[str, Any]) -> str:
    number = transportation.get("disassembledName") or transportation.get("number")
    if number:
        return str(number)
    return str(transportation.get("name") or "?")


def _is_cancelled(event: dict[str, Any]) -> bool:
    status = event.get("realtimeStatus") or []
    if isinstance(status, str):
        status = [status]
    return any("CANCEL" in str(item).upper() for item in status)


def _alerts(event: dict[str, Any]) -> list[dict[str, str]]:
    alerts: list[dict[str, str]] = []
    infos = event.get("infos") or []
    if not isinstance(infos, list):
        return alerts
    for info in infos:
        if not isinstance(info, dict):
            continue
        header = info.get("subtitle") or info.get("title") or ""
        description = info.get("content") or ""
        if not header and not description:
            continue
        alerts.append(
            {
                "header": str(header),
                "description": str(description),
                "severity": str(info.get("priority") or ""),
            }
        )
    return alerts


def _trip_id(transportation: dict[str, Any], planned: datetime, event: dict[str, Any]) -> str:
    props = transportation.get("properties") or {}
    trip = props.get("AVMSTripID") or props.get("tripCode")
    if trip:
        return str(trip)
    raw = f"{transportation.get('id', '')}|{planned.isoformat()}|{event.get('location', {}).get('id', '')}"
    return hashlib.sha1(raw.encode()).hexdigest()[:12]  # noqa: S324 - not security relevant


def parse_departures(payload: dict[str, Any]) -> list[Departure]:
    """Convert a XML_DM_REQUEST rapidJSON answer into Departure objects."""
    if not isinstance(payload, dict):
        raise EfaDataError("Unexpected departure monitor answer")
    events = payload.get("stopEvents")
    if events is None:
        # Ambiguous stop name or no data: EFA then returns suggestions only.
        if payload.get("locations"):
            raise EfaDataError("Stop is ambiguous, use the stop ID")
        return []
    departures: list[Departure] = []
    for event in events:
        if not isinstance(event, dict):
            continue
        planned = parse_time(event.get("departureTimePlanned") or event.get("departureTimeBaseTimetable"))
        if planned is None:
            continue
        transportation = event.get("transportation") or {}
        destination = (transportation.get("destination") or {}).get("name") or str(
            transportation.get("description") or ""
        )
        location_props = (event.get("location") or {}).get("properties") or {}
        departures.append(
            Departure(
                line=_line_name(transportation),
                line_id=str(transportation.get("id") or ""),
                direction=str(destination),
                transport=_transport_for(transportation),
                planned=planned,
                estimated=parse_time(event.get("departureTimeEstimated")),
                cancelled=_is_cancelled(event),
                trip_id=_trip_id(transportation, planned, event),
                scheduled_track=location_props.get("plannedPlatform") or None,
                track=location_props.get("platform") or None,
                alerts=_alerts(event),
            )
        )
    departures.sort(key=lambda dep: dep.effective)
    return departures


def parse_stops(payload: dict[str, Any]) -> list[Stop]:
    """Convert a XML_STOPFINDER_REQUEST rapidJSON answer into Stop objects."""
    if not isinstance(payload, dict):
        raise EfaDataError("Unexpected stop finder answer")
    stops: list[Stop] = []
    seen: set[str] = set()
    for location in payload.get("locations") or []:
        if not isinstance(location, dict):
            continue
        if location.get("type") not in (None, "stop", "any"):
            continue
        stop_id = location.get("id")
        if not stop_id or str(stop_id) in seen:
            continue
        seen.add(str(stop_id))
        coord = location.get("coord") or []
        lat = lon = None
        if isinstance(coord, list) and len(coord) >= 2:
            lat, lon = coord[0], coord[1]
        name = location.get("name") or location.get("disassembledName") or str(stop_id)
        stops.append(Stop(str(stop_id), str(name), lat, lon))
    return stops


class EfaClient:
    """Client for one EFA endpoint."""

    def __init__(self, session: aiohttp.ClientSession, base_url: str) -> None:
        self._session = session
        self._base_url = normalize_endpoint(base_url)

    async def _request(self, command: str, params: dict[str, Any]) -> dict[str, Any]:
        query = {
            "outputFormat": "rapidJSON",
            "coordOutputFormat": "WGS84[dd.ddddd]",
            "language": "de",
            **params,
        }
        url = f"{self._base_url}{command}"
        try:
            async with self._session.get(url, params=query, timeout=REQUEST_TIMEOUT) as response:
                if response.status != 200:
                    raise EfaConnectionError(f"{url} answered HTTP {response.status}")
                # EFA often sends JSON with a text/html content type.
                text = await response.text()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise EfaConnectionError(f"Cannot reach {url}: {err}") from err
        try:
            return json.loads(text)
        except ValueError as err:
            raise EfaDataError(f"{url} did not return JSON") from err

    async def validate(self) -> None:
        """Raise if the endpoint does not speak rapidJSON."""
        payload = await self._request("XML_SYSTEMINFO_REQUEST", {})
        if "version" not in payload and "ptKernel" not in payload:
            raise EfaDataError("Endpoint does not look like an EFA rapidJSON service")

    async def search_stops(self, query: str) -> list[Stop]:
        """Search stops by (partial) name."""
        payload = await self._request(
            "XML_STOPFINDER_REQUEST",
            {"type_sf": "any", "name_sf": query, "anyObjFilter_sf": 2, "anyMaxSizeHitList": 15},
        )
        return parse_stops(payload)

    async def get_departures(self, stop_id: str, limit: int = 100) -> list[Departure]:
        """Return the next departures at a stop including real-time data."""
        payload = await self._request(
            "XML_DM_REQUEST",
            {
                "type_dm": "stop",
                "name_dm": stop_id,
                "mode": "direct",
                "useRealtime": 1,
                "useProxFootSearch": 0,
                "limit": limit,
                "locationServerActive": 1,
                "itdDateTimeDepArr": "dep",
            },
        )
        return parse_departures(payload)
