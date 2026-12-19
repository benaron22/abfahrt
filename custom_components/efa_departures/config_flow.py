"""Config flow for EFA Departures: pick endpoint, stop and lines."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
)

from .api import Departure, EfaClient, EfaDataError, EfaError, Stop, normalize_endpoint
from .const import (
    CONF_CONNECTIONS,
    CONF_CUSTOM_ENDPOINT,
    CONF_ENDPOINT,
    CONF_LATITUDE,
    CONF_LONGITUDE,
    CONF_MAX_DEPARTURES,
    CONF_SCAN_INTERVAL,
    CONF_STOP_ID,
    CONF_STOP_NAME,
    CONF_STOP_QUERY,
    CUSTOM_ENDPOINT,
    DEFAULT_ENDPOINT,
    DEFAULT_MAX_DEPARTURES,
    DEFAULT_SCAN_INTERVAL,
    DEPARTURE_REQUEST_LIMIT,
    DOMAIN,
    ENDPOINTS,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)


def _connection_options(
    departures: list[Departure], keep: list[str] | None = None
) -> list[SelectOptionDict]:
    """Unique line/direction combinations, sorted naturally by line."""
    found: dict[str, str] = {}
    for dep in departures:
        found.setdefault(dep.connection_key, f"{dep.line} → {dep.direction}")
    for key in keep or []:
        line, _, direction = key.partition("|")
        found.setdefault(key, f"{line} → {direction}")

    def sort_key(item: tuple[str, str]) -> tuple[int, str, str]:
        line = item[0].split("|", 1)[0]
        digits = "".join(ch for ch in line if ch.isdigit())
        return (int(digits) if digits else 10**6, line, item[1])

    return [
        SelectOptionDict(value=key, label=label)
        for key, label in sorted(found.items(), key=sort_key)
    ]


class EfaDeparturesConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the initial setup."""

    VERSION = 1

    def __init__(self) -> None:
        self._endpoint: str = ""
        self._stops: dict[str, Stop] = {}
        self._stop: Stop | None = None
        self._departures: list[Departure] = []

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> EfaDeparturesOptionsFlow:  # noqa: ANN001
        return EfaDeparturesOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Step 1: endpoint and stop search."""
        errors: dict[str, str] = {}
        if user_input is not None:
            choice = user_input[CONF_ENDPOINT]
            if choice == CUSTOM_ENDPOINT:
                custom = (user_input.get(CONF_CUSTOM_ENDPOINT) or "").strip()
                if not custom.startswith(("http://", "https://")):
                    errors[CONF_CUSTOM_ENDPOINT] = "invalid_url"
                endpoint = custom
            else:
                endpoint = ENDPOINTS[choice][1]
            if not errors:
                self._endpoint = normalize_endpoint(endpoint)
                client = EfaClient(async_get_clientsession(self.hass), self._endpoint)
                try:
                    await client.validate()
                    stops = await client.search_stops(user_input[CONF_STOP_QUERY].strip())
                except EfaDataError:
                    errors["base"] = "invalid_endpoint"
                except EfaError:
                    errors["base"] = "cannot_connect"
                except Exception:  # noqa: BLE001
                    _LOGGER.exception("Unexpected error while searching stops")
                    errors["base"] = "unknown"
                else:
                    if not stops:
                        errors[CONF_STOP_QUERY] = "no_stops"
                    else:
                        self._stops = {stop.stop_id: stop for stop in stops}
                        return await self.async_step_stop()

        endpoint_options = [
            SelectOptionDict(value=key, label=label) for key, (label, _url) in ENDPOINTS.items()
        ] + [SelectOptionDict(value=CUSTOM_ENDPOINT, label="Custom URL")]
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_ENDPOINT,
                    default=(user_input or {}).get(CONF_ENDPOINT, DEFAULT_ENDPOINT),
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=endpoint_options,
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Optional(
                    CONF_CUSTOM_ENDPOINT, default=(user_input or {}).get(CONF_CUSTOM_ENDPOINT, "")
                ): TextSelector(),
                vol.Required(
                    CONF_STOP_QUERY, default=(user_input or {}).get(CONF_STOP_QUERY, "")
                ): TextSelector(),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_stop(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Step 2: choose one of the found stops."""
        errors: dict[str, str] = {}
        if user_input is not None:
            stop = self._stops[user_input[CONF_STOP_ID]]
            await self.async_set_unique_id(f"{self._endpoint}|{stop.stop_id}")
            self._abort_if_unique_id_configured()
            client = EfaClient(async_get_clientsession(self.hass), self._endpoint)
            try:
                self._departures = await client.get_departures(stop.stop_id, DEPARTURE_REQUEST_LIMIT)
            except EfaError:
                errors["base"] = "cannot_connect"
            else:
                if not self._departures:
                    errors["base"] = "no_departures"
                else:
                    self._stop = stop
                    return await self.async_step_connections()

        options = [
            SelectOptionDict(value=stop.stop_id, label=stop.name) for stop in self._stops.values()
        ]
        schema = vol.Schema(
            {
                vol.Required(CONF_STOP_ID): SelectSelector(
                    SelectSelectorConfig(options=options, mode=SelectSelectorMode.LIST)
                )
            }
        )
        return self.async_show_form(step_id="stop", data_schema=schema, errors=errors)

    async def async_step_connections(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Step 3: choose the lines (and directions) to show."""
        assert self._stop is not None
        errors: dict[str, str] = {}
        if user_input is not None:
            if not user_input[CONF_CONNECTIONS]:
                errors["base"] = "no_connections"
            else:
                return self.async_create_entry(
                    title=self._stop.name,
                    data={
                        CONF_ENDPOINT: self._endpoint,
                        CONF_STOP_ID: self._stop.stop_id,
                        CONF_STOP_NAME: self._stop.name,
                        CONF_LATITUDE: self._stop.latitude,
                        CONF_LONGITUDE: self._stop.longitude,
                    },
                    options={
                        CONF_CONNECTIONS: user_input[CONF_CONNECTIONS],
                        CONF_SCAN_INTERVAL: DEFAULT_SCAN_INTERVAL,
                        CONF_MAX_DEPARTURES: DEFAULT_MAX_DEPARTURES,
                    },
                )

        schema = vol.Schema(
            {
                vol.Required(CONF_CONNECTIONS, default=[]): SelectSelector(
                    SelectSelectorConfig(
                        options=_connection_options(self._departures),
                        multiple=True,
                        mode=SelectSelectorMode.LIST,
                    )
                )
            }
        )
        return self.async_show_form(
            step_id="connections",
            data_schema=schema,
            errors=errors,
            description_placeholders={"stop": self._stop.name},
        )


class EfaDeparturesOptionsFlow(OptionsFlow):
    """Change the selected lines or the polling behaviour later on."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        entry = self.config_entry
        current = list(entry.options.get(CONF_CONNECTIONS, []))

        if user_input is not None:
            if not user_input[CONF_CONNECTIONS]:
                errors["base"] = "no_connections"
            else:
                return self.async_create_entry(
                    data={
                        CONF_CONNECTIONS: user_input[CONF_CONNECTIONS],
                        CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL]),
                        CONF_MAX_DEPARTURES: int(user_input[CONF_MAX_DEPARTURES]),
                    }
                )

        departures: list[Departure] = []
        try:
            client = EfaClient(async_get_clientsession(self.hass), entry.data[CONF_ENDPOINT])
            departures = await client.get_departures(entry.data[CONF_STOP_ID], DEPARTURE_REQUEST_LIMIT)
        except EfaError:
            # Offline: still allow changing the interval / removing lines.
            _LOGGER.debug("Could not load lines for options flow", exc_info=True)

        schema = vol.Schema(
            {
                vol.Required(CONF_CONNECTIONS, default=current): SelectSelector(
                    SelectSelectorConfig(
                        options=_connection_options(departures, keep=current),
                        multiple=True,
                        mode=SelectSelectorMode.LIST,
                    )
                ),
                vol.Required(
                    CONF_SCAN_INTERVAL,
                    default=entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_SCAN_INTERVAL,
                        max=MAX_SCAN_INTERVAL,
                        step=10,
                        unit_of_measurement="s",
                        mode=NumberSelectorMode.BOX,
                    )
                ),
                vol.Required(
                    CONF_MAX_DEPARTURES,
                    default=entry.options.get(CONF_MAX_DEPARTURES, DEFAULT_MAX_DEPARTURES),
                ): NumberSelector(
                    NumberSelectorConfig(min=1, max=20, step=1, mode=NumberSelectorMode.BOX)
                ),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
