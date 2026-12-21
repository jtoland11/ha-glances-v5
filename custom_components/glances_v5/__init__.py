"""The Glances v5 integration.

Custom integration exposing sensors from Glances v4 and v5 servers, with
automatic API version detection.  Built on the vendored API client
(:mod:`api`) and the normalization parsers (:mod:`parser_v4` /
:mod:`parser_v5`).
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_SSL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
    Platform,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    ConfigEntryError,
    ConfigEntryNotReady,
)

from .api import (
    GlancesApiAuthorizationError,
    GlancesApiError,
    GlancesApiVersionMismatch,
    GlancesClient,
)
from .const import DEFAULT_SSL, DEFAULT_TIMEOUT, DEFAULT_VERIFY_SSL
from .coordinator import GlancesV5DataUpdateCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.SENSOR]


async def async_setup(hass: HomeAssistant, config: dict[str, Any]) -> bool:
    """Set up the Glances v5 integration (config-flow only)."""
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Glances v5 from a config entry."""
    client = GlancesClient(
        entry.data[CONF_HOST],
        entry.data[CONF_PORT],
        ssl=entry.data.get(CONF_SSL, DEFAULT_SSL),
        verify_ssl=entry.data.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL),
        username=entry.data.get(CONF_USERNAME),
        password=entry.data.get(CONF_PASSWORD),
        timeout=DEFAULT_TIMEOUT,
    )
    try:
        await client.detect_version()
    except GlancesApiAuthorizationError as err:
        await client.close()
        raise ConfigEntryAuthFailed from err
    except GlancesApiVersionMismatch as err:
        # The server answered, but exposes no supported API (v4/v5); this
        # will not fix itself on retry — the user must reconfigure.
        await client.close()
        raise ConfigEntryError(
            f"No supported Glances API (v4 or v5) at {entry.data[CONF_HOST]}"
        ) from err
    except GlancesApiError as err:
        # Connection problems are retried with backoff.
        await client.close()
        raise ConfigEntryNotReady from err

    _LOGGER.debug(
        "Connected to Glances API v%d (%s) at %s",
        client.api_version,
        client.glances_version or "unknown version",
        entry.data[CONF_HOST],
    )

    coordinator = GlancesV5DataUpdateCoordinator(hass, entry, client)
    try:
        await coordinator.async_config_entry_first_refresh()
        entry.runtime_data = coordinator
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except Exception:
        await client.close()
        raise
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok and (coordinator := getattr(entry, "runtime_data", None)) is not None:
        await coordinator.client.close()
    return unload_ok
