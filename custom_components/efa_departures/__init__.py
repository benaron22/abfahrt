"""The EFA Departures integration."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import EfaClient
from .const import CONF_ENDPOINT
from .coordinator import EfaConfigEntry, EfaCoordinator

PLATFORMS: list[Platform] = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: EfaConfigEntry) -> bool:
    """Set up EFA Departures from a config entry."""
    client = EfaClient(async_get_clientsession(hass), entry.data[CONF_ENDPOINT])
    coordinator = EfaCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload_on_update))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: EfaConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_reload_on_update(hass: HomeAssistant, entry: EfaConfigEntry) -> None:
    """Reload when the options (selected lines, interval) change."""
    await hass.config_entries.async_reload(entry.entry_id)
