"""Constants for the EFA Departures integration."""

from __future__ import annotations

DOMAIN = "efa_departures"

# Config entry data
CONF_ENDPOINT = "endpoint"
CONF_CUSTOM_ENDPOINT = "custom_endpoint"
CONF_STOP_QUERY = "stop_query"
CONF_STOP_ID = "stop_id"
CONF_STOP_NAME = "stop_name"
CONF_LATITUDE = "latitude"
CONF_LONGITUDE = "longitude"

# Options
CONF_CONNECTIONS = "connections"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_MAX_DEPARTURES = "max_departures"

DEFAULT_SCAN_INTERVAL = 60  # seconds
MIN_SCAN_INTERVAL = 30
MAX_SCAN_INTERVAL = 600
DEFAULT_MAX_DEPARTURES = 10

# How many departures are requested from EFA per poll. Must be large enough
# to cover every selected line even at busy stops.
DEPARTURE_REQUEST_LIMIT = 100

CUSTOM_ENDPOINT = "custom"

# Known EFA endpoints with the rapidJSON interface. The first entry is the
# default. Not every verbund returns real-time data on every endpoint, use
# "custom" for anything not listed here.
ENDPOINTS: dict[str, tuple[str, str]] = {
    "efa_de": ("Deutschlandweit (efa.de)", "https://www.efa.de/efa/"),
    "vrr": ("VRR (Rhein-Ruhr)", "https://efa.vrr.de/standard/"),
    "moby": ("MoBY (Bahnland Bayern)", "https://bahnland-bayern.de/efa/"),
    "vgn": ("VGN (Nürnberg)", "https://efa.vgn.de/vgnExt_oeffi/"),
    "mvv": ("MVV (München)", "https://efa.mvv-muenchen.de/ng/"),
    "vvs": ("VVS (Stuttgart)", "https://www3.vvs.de/mngvvs/"),
    "vrn": ("VRN (Rhein-Neckar)", "https://www.vrn.de/mngvrn/"),
    "bsvg": ("Braunschweiger Verkehrs-GmbH", "https://bsvg.efa.de/bsvagstd/"),
}
DEFAULT_ENDPOINT = "efa_de"

ATTRIBUTION = "Data provided by an EFA (Elektronische Fahrplanauskunft) service"
