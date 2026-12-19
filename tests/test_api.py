"""Unit tests for the EFA parsing logic (no Home Assistant required).

NOTE: the fixtures below are hand-written to follow the documented structure of
the EFA rapidJSON interface. They are not recordings of a live service.
"""

from __future__ import annotations

import importlib.util
from datetime import datetime, timezone
from pathlib import Path

import pytest

_API_PATH = Path(__file__).parent.parent / "custom_components" / "efa_departures" / "api.py"
_spec = importlib.util.spec_from_file_location("efa_api", _API_PATH)
api = importlib.util.module_from_spec(_spec)
import sys

sys.modules["efa_api"] = api
_spec.loader.exec_module(api)


def _event(**overrides):
    event = {
        "departureTimePlanned": "2026-12-19T17:30:00Z",
        "departureTimeEstimated": "2026-12-19T17:33:00Z",
        "realtimeStatus": ["MONITORED"],
        "location": {"id": "25000031", "properties": {"plannedPlatform": "2", "platform": "3"}},
        "transportation": {
            "id": "xyz:10001: :H",
            "name": "Stadtbahn 10",
            "disassembledName": "10",
            "destination": {"name": "Ahlem"},
            "product": {"class": 3},
            "properties": {"AVMSTripID": "trip-1"},
        },
        "infos": [{"subtitle": "Baustelle", "content": "Umleitung", "priority": "high"}],
    }
    event.update(overrides)
    return event


def test_parse_departure_with_delay():
    (dep,) = api.parse_departures({"stopEvents": [_event()]})
    assert dep.line == "10"
    assert dep.direction == "Ahlem"
    assert dep.transport == "TRAM"
    assert dep.delay == 3
    assert dep.estimated == datetime(2026, 12, 19, 17, 33, tzinfo=timezone.utc)
    assert dep.trip_id == "trip-1"
    assert dep.scheduled_track == "2" and dep.track == "3"
    assert dep.alerts == [{"header": "Baustelle", "description": "Umleitung", "severity": "high"}]
    assert dep.connection_key == "10|Ahlem"


def test_no_realtime_means_no_delay():
    (dep,) = api.parse_departures({"stopEvents": [_event(departureTimeEstimated=None)]})
    assert dep.estimated is None
    assert dep.delay is None
    assert dep.effective == dep.planned


def test_cancelled_detection():
    (dep,) = api.parse_departures({"stopEvents": [_event(realtimeStatus=["MONITORED", "TRIP_CANCELLED"])]})
    assert dep.cancelled is True


def test_sorted_by_effective_time():
    late = _event(departureTimePlanned="2026-12-19T17:20:00Z", departureTimeEstimated="2026-12-19T17:40:00Z")
    early = _event(departureTimePlanned="2026-12-19T17:35:00Z", departureTimeEstimated=None)
    deps = api.parse_departures({"stopEvents": [late, early]})
    assert [d.effective.minute for d in deps] == [35, 40]


def test_long_distance_and_bus_mapping():
    ice = _event()
    ice["transportation"] = {**ice["transportation"], "name": "ICE 590", "product": {"class": 0}}
    bus = _event()
    bus["transportation"] = {**bus["transportation"], "product": {"class": 5}}
    deps = api.parse_departures({"stopEvents": [ice, bus]})
    assert {d.transport for d in deps} == {"LONG_DISTANCE", "BUS"}


def test_ambiguous_stop_raises():
    with pytest.raises(api.EfaDataError):
        api.parse_departures({"locations": [{"id": "1"}]})


def test_empty_answer_is_empty_list():
    assert api.parse_departures({}) == []


def test_parse_stops_dedupes_and_reads_coords():
    payload = {
        "locations": [
            {"id": "1", "name": "Hannover, Hauptbahnhof", "type": "stop", "coord": [52.376, 9.741]},
            {"id": "1", "name": "duplicate", "type": "stop"},
            {"id": "2", "name": "Some street", "type": "street"},
            {"id": "3", "name": "Other stop", "type": "stop"},
        ]
    }
    stops = api.parse_stops(payload)
    assert [s.stop_id for s in stops] == ["1", "3"]
    assert stops[0].latitude == 52.376 and stops[0].longitude == 9.741


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://efa.example.de/efa", "https://efa.example.de/efa/"),
        ("https://efa.example.de/efa/XML_DM_REQUEST", "https://efa.example.de/efa/"),
        ("  https://efa.example.de/efa//  ", "https://efa.example.de/efa/"),
    ],
)
def test_normalize_endpoint(raw, expected):
    assert api.normalize_endpoint(raw) == expected


def test_parse_time_variants():
    assert api.parse_time("2026-12-19T17:30:00Z") == datetime(2026, 12, 19, 17, 30, tzinfo=timezone.utc)
    assert api.parse_time("2026-12-19T18:30:00+01:00") == datetime(2026, 12, 19, 17, 30, tzinfo=timezone.utc)
    assert api.parse_time("garbage") is None
    assert api.parse_time(None) is None
