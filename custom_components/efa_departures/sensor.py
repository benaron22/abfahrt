"""Sensors for EFA Departures.

For every selected connection (line + direction at the stop) three sensors are
created, mirroring the layout the Departures Card expects:

* ``<stop> <line> <direction>``: timestamp of the next scheduled departure,
  attributes carry ``line_name``, ``direction``, ``transport`` and ``times``
* ``... expected departure``: real-time departure of the next trip
* ``... delay``: delay of the next trip in minutes

Each hub additionally gets a diagnostic "last update" sensor.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .api import Departure
from .const import (
    ATTRIBUTION,
    CONF_CONNECTIONS,
    CONF_LATITUDE,
    CONF_LONGITUDE,
    CONF_MAX_DEPARTURES,
    CONF_STOP_ID,
    CONF_STOP_NAME,
    DEFAULT_MAX_DEPARTURES,
    DOMAIN,
)
from .coordinator import EfaConfigEntry, EfaCoordinator

PARALLEL_UPDATES = 0

DEPARTED_TOLERANCE_SECONDS = 30


def split_connection_key(key: str) -> tuple[str, str]:
    """Split a stored connection key into line and direction."""
    line, _, direction = key.partition("|")
    return line, direction


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EfaConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the sensors of a hub."""
    coordinator = entry.runtime_data
    entities: list[SensorEntity] = [EfaLastUpdateSensor(coordinator, entry)]
    for key in entry.options.get(CONF_CONNECTIONS, []):
        entities.append(EfaDepartureSensor(coordinator, entry, key))
        entities.append(EfaExpectedDepartureSensor(coordinator, entry, key))
        entities.append(EfaDelaySensor(coordinator, entry, key))
    async_add_entities(entities)


def _device_info(entry: EfaConfigEntry) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
        manufacturer="EFA",
        model=entry.data[CONF_STOP_NAME],
        entry_type=DeviceEntryType.SERVICE,
    )


class _EfaBaseSensor(CoordinatorEntity[EfaCoordinator], SensorEntity):
    """Common bits of all sensors."""

    _attr_has_entity_name = True
    _attr_attribution = ATTRIBUTION

    def __init__(self, coordinator: EfaCoordinator, entry: EfaConfigEntry) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._attr_device_info = _device_info(entry)


class _EfaConnectionSensor(_EfaBaseSensor):
    """Base class for sensors bound to one line + direction."""

    _suffix = ""
    _label = ""

    def __init__(self, coordinator: EfaCoordinator, entry: EfaConfigEntry, key: str) -> None:
        super().__init__(coordinator, entry)
        self._key = key
        self._line, self._direction = split_connection_key(key)
        self._attr_unique_id = f"{entry.entry_id}_{key}{self._suffix}"
        name = f"{entry.data[CONF_STOP_NAME]} {self._line} {self._direction}"
        if self._label:
            name = f"{name} {self._label}"
        # The name already contains the stop, so do not prefix the device name.
        self._attr_has_entity_name = False
        self._attr_name = name

    def _upcoming(self) -> list[Departure]:
        """Departures of this connection that have not left yet."""
        if self.coordinator.data is None:
            return []
        now = dt_util.utcnow().timestamp()
        return [
            dep
            for dep in self.coordinator.data.departures
            if dep.connection_key == self._key
            and dep.effective.timestamp() > now - DEPARTED_TOLERANCE_SECONDS
        ]

    def _next(self) -> Departure | None:
        for dep in self._upcoming():
            if not dep.cancelled:
                return dep
        return None


class EfaDepartureSensor(_EfaConnectionSensor):
    """Timestamp sensor with the departures list as attribute."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _unrecorded_attributes = frozenset({"times"})

    @property
    def native_value(self) -> datetime | None:
        dep = self._next()
        return dep.planned if dep else None

    @property
    def icon(self) -> str | None:
        upcoming = self._upcoming()
        transport = upcoming[0].transport if upcoming else None
        return {
            "BUS": "mdi:bus",
            "TRAM": "mdi:tram",
            "SUBWAY": "mdi:subway-variant",
            "SUBURBAN": "mdi:train",
            "REGIONAL_RAIL": "mdi:train",
            "LONG_DISTANCE": "mdi:train",
            "FERRY": "mdi:ferry",
            "FUNICULAR": "mdi:gondola",
        }.get(transport or "", "mdi:bus-clock")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        max_departures = self._entry.options.get(CONF_MAX_DEPARTURES, DEFAULT_MAX_DEPARTURES)
        upcoming = self._upcoming()[:max_departures]
        first = upcoming[0] if upcoming else None
        return {
            "line_name": self._line,
            "line_id": first.line_id if first else None,
            "direction": self._direction,
            "transport": first.transport if first else None,
            "stop_name": self._entry.data[CONF_STOP_NAME],
            "stop_id": self._entry.data[CONF_STOP_ID],
            "latitude": self._entry.data.get(CONF_LATITUDE),
            "longitude": self._entry.data.get(CONF_LONGITUDE),
            "times": [
                {
                    "planned": dep.planned.isoformat(),
                    "estimated": dep.estimated.isoformat() if dep.estimated else None,
                    "delay": dep.delay,
                    "trip_id": dep.trip_id,
                    "cancelled": dep.cancelled,
                    "head_sign": dep.direction,
                    "scheduled_track": dep.scheduled_track,
                    "track": dep.track,
                    "alerts": dep.alerts,
                }
                for dep in upcoming
            ],
        }


class EfaExpectedDepartureSensor(_EfaConnectionSensor):
    """Real-time departure of the next trip."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _suffix = "_expected"
    _label = "expected departure"

    @property
    def native_value(self) -> datetime | None:
        dep = self._next()
        return dep.effective if dep else None


class EfaDelaySensor(_EfaConnectionSensor):
    """Delay of the next trip in minutes."""

    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_state_class = SensorStateClass.MEASUREMENT
    _suffix = "_delay"
    _label = "delay"

    @property
    def native_value(self) -> int | None:
        dep = self._next()
        return dep.delay if dep else None


class EfaLastUpdateSensor(_EfaBaseSensor):
    """Diagnostic sensor with the time of the last successful refresh."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "last_update"

    def __init__(self, coordinator: EfaCoordinator, entry: EfaConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_last_update"

    @property
    def native_value(self) -> datetime | None:
        return self.coordinator.data.updated if self.coordinator.data else None
