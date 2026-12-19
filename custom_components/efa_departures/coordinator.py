"""Data update coordinator for EFA Departures."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import Departure, EfaClient, EfaError
from .const import (
    CONF_SCAN_INTERVAL,
    CONF_STOP_ID,
    DEFAULT_SCAN_INTERVAL,
    DEPARTURE_REQUEST_LIMIT,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

# Short API outages are bridged with the last known data for this long.
CACHE_GRACE = timedelta(minutes=5)
# Departed trips stay in the list this long (needed for the "now leaving" state).
DEPARTED_TOLERANCE = timedelta(seconds=30)


@dataclass
class EfaData:
    """Result of one update."""

    departures: list[Departure]
    updated: datetime


type EfaConfigEntry = ConfigEntry[EfaCoordinator]


class EfaCoordinator(DataUpdateCoordinator[EfaData]):
    """Fetches all departures of one stop; sensors filter by line."""

    config_entry: EfaConfigEntry

    def __init__(self, hass: HomeAssistant, entry: EfaConfigEntry, client: EfaClient) -> None:
        interval = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title}",
            update_interval=timedelta(seconds=interval),
        )
        self._client = client
        self._stop_id: str = entry.data[CONF_STOP_ID]

    async def _async_update_data(self) -> EfaData:
        now = dt_util.utcnow()
        try:
            departures = await self._client.get_departures(self._stop_id, DEPARTURE_REQUEST_LIMIT)
        except EfaError as err:
            if self.data is not None and now - self.data.updated < CACHE_GRACE:
                _LOGGER.debug("EFA request failed (%s), serving cached data", err)
                return EfaData(
                    departures=[
                        dep for dep in self.data.departures if dep.effective > now - DEPARTED_TOLERANCE
                    ],
                    updated=self.data.updated,
                )
            raise UpdateFailed(f"Error talking to EFA: {err}") from err
        return EfaData(departures=departures, updated=now)
