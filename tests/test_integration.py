"""Home Assistant level tests: config flow and sensors with a mocked EFA client."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.efa_departures.api import Departure, EfaConnectionError, Stop
from custom_components.efa_departures.const import (
    CONF_CONNECTIONS,
    CONF_ENDPOINT,
    CONF_LATITUDE,
    CONF_LONGITUDE,
    CONF_MAX_DEPARTURES,
    CONF_SCAN_INTERVAL,
    CONF_STOP_ID,
    CONF_STOP_NAME,
    CONF_STOP_QUERY,
    DOMAIN,
)

STOP = Stop("25000031", "Hauptbahnhof", 52.37, 9.74)


@pytest.fixture(autouse=True)
def _enable_custom_integrations(enable_custom_integrations):
    """Allow Home Assistant to load the integration from this repository."""
    yield


def _departures() -> list[Departure]:
    now = dt_util.utcnow()

    def dep(line, direction, minutes, delay=None, cancelled=False, transport="TRAM"):
        planned = now + timedelta(minutes=minutes)
        return Departure(
            line=line,
            line_id=f"id-{line}",
            direction=direction,
            transport=transport,
            planned=planned,
            estimated=planned + timedelta(minutes=delay) if delay is not None else None,
            cancelled=cancelled,
            trip_id=f"{line}-{minutes}",
            scheduled_track="1",
            track="1",
        )

    return [
        dep("10", "Ahlem", 3, cancelled=True),
        dep("10", "Ahlem", 8, delay=2),
        dep("10", "Ahlem", 18, delay=0),
        dep("17", "Messe", 5, delay=4),
        dep("200", "Flughafen", 6, transport="BUS"),
    ]


def _client() -> MagicMock:
    client = MagicMock()
    client.validate = AsyncMock()
    client.search_stops = AsyncMock(return_value=[STOP])
    client.get_departures = AsyncMock(return_value=_departures())
    return client


async def test_full_config_flow(hass: HomeAssistant) -> None:
    client = _client()
    with (
        patch("custom_components.efa_departures.config_flow.EfaClient", return_value=client),
        patch("custom_components.efa_departures.EfaClient", return_value=client),
    ):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        assert result["step_id"] == "user"

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_ENDPOINT: "efa_de", CONF_STOP_QUERY: "Haupt"}
        )
        assert result["step_id"] == "stop"

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_STOP_ID: STOP.stop_id}
        )
        assert result["step_id"] == "connections"
        offered = [o["value"] for o in result["data_schema"].schema[CONF_CONNECTIONS].config["options"]]
        # cancelled trips must not duplicate options; sorted numerically by line
        assert offered == ["10|Ahlem", "17|Messe", "200|Flughafen"]

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_CONNECTIONS: ["10|Ahlem", "200|Flughafen"]}
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Hauptbahnhof"
    assert result["options"][CONF_CONNECTIONS] == ["10|Ahlem", "200|Flughafen"]

    next_trip = hass.states.get("sensor.hauptbahnhof_10_ahlem")
    assert next_trip is not None
    attrs = next_trip.attributes
    assert attrs["line_name"] == "10"
    assert attrs["direction"] == "Ahlem"
    assert attrs["transport"] == "TRAM"
    assert len(attrs["times"]) == 3  # includes the cancelled trip
    assert attrs["times"][0]["cancelled"] is True
    assert attrs["times"][1]["delay"] == 2
    # state skips the cancelled trip and is the *planned* time of the next one
    # (HA drops microseconds from timestamp states; real EFA times have none)
    assert next_trip.state[:19] == attrs["times"][1]["planned"][:19]

    assert hass.states.get("sensor.hauptbahnhof_10_ahlem_delay").state == "2"
    assert hass.states.get("sensor.hauptbahnhof_10_ahlem_expected_departure") is not None
    # no real-time data for the bus: delay unknown
    assert hass.states.get("sensor.hauptbahnhof_200_flughafen_delay").state == "unknown"
    # line 17 was not selected
    assert hass.states.get("sensor.hauptbahnhof_17_messe") is None


async def test_duplicate_stop_aborts(hass: HomeAssistant) -> None:
    MockConfigEntry(
        domain=DOMAIN,
        unique_id="https://www.efa.de/efa/|25000031",
        data={},
    ).add_to_hass(hass)
    client = _client()
    with patch("custom_components.efa_departures.config_flow.EfaClient", return_value=client):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_ENDPOINT: "efa_de", CONF_STOP_QUERY: "Haupt"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_STOP_ID: STOP.stop_id}
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_cannot_connect_shows_error(hass: HomeAssistant) -> None:
    client = _client()
    client.validate = AsyncMock(side_effect=EfaConnectionError("boom"))
    with patch("custom_components.efa_departures.config_flow.EfaClient", return_value=client):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_ENDPOINT: "efa_de", CONF_STOP_QUERY: "Haupt"}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_options_flow_changes_lines(hass: HomeAssistant) -> None:
    client = _client()
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Hauptbahnhof",
        unique_id="https://www.efa.de/efa/|25000031",
        data={
            CONF_ENDPOINT: "https://www.efa.de/efa/",
            CONF_STOP_ID: STOP.stop_id,
            CONF_STOP_NAME: STOP.name,
            CONF_LATITUDE: STOP.latitude,
            CONF_LONGITUDE: STOP.longitude,
        },
        options={CONF_CONNECTIONS: ["10|Ahlem"], CONF_SCAN_INTERVAL: 60, CONF_MAX_DEPARTURES: 10},
    )
    entry.add_to_hass(hass)
    with (
        patch("custom_components.efa_departures.config_flow.EfaClient", return_value=client),
        patch("custom_components.efa_departures.EfaClient", return_value=client),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert hass.states.get("sensor.hauptbahnhof_17_messe") is None

        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert result["step_id"] == "init"
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            {
                CONF_CONNECTIONS: ["10|Ahlem", "17|Messe"],
                CONF_SCAN_INTERVAL: 120,
                CONF_MAX_DEPARTURES: 5,
            },
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert hass.states.get("sensor.hauptbahnhof_17_messe") is not None
    assert entry.options[CONF_SCAN_INTERVAL] == 120
