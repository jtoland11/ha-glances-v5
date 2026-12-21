"""Coordinator for the Glances v5 integration."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
)
from homeassistant.util.dt import utcnow

from .api import GlancesApiAuthorizationError, GlancesApiError, GlancesClient
from .const import API_V5, DEFAULT_SCAN_INTERVAL, DOMAIN
from .parser_v4 import parse_data as parse_v4_data
from .parser_v5 import parse_data as parse_v5_data

_LOGGER = logging.getLogger(__name__)


class GlancesV5DataUpdateCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Poll a Glances v4/v5 server and normalize its payload.

    The normalized dict has the same shape for both server versions (see
    ``parser_v4``/``parser_v5``), so the sensor platform stays
    version-agnostic.
    """

    config_entry: ConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, client: GlancesClient
    ) -> None:
        """Initialize the coordinator."""
        self.host: str = entry.data[CONF_HOST]
        self.client = client
        #: System description ("hr_name") from the server, used as the
        #: device model; updated on every successful poll.
        self.hr_name: str | None = None
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} - {self.host}",
            update_interval=DEFAULT_SCAN_INTERVAL,
        )

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch and normalize the latest data from the Glances server."""
        try:
            payload = await self.client.get_all()
        except GlancesApiAuthorizationError as err:
            raise ConfigEntryAuthFailed from err
        except GlancesApiError as err:
            raise UpdateFailed(str(err)) from err

        # Remember the system description for the device registry (model).
        system = payload.get("system")
        if isinstance(system, dict) and isinstance(
            hr_name := system.get("hr_name"), str
        ):
            self.hr_name = hr_name

        if self.client.api_version == API_V5:
            data = parse_v5_data(payload)
        else:
            data = parse_v4_data(payload)
        return self._add_computed_values(data)

    def _add_computed_values(self, data: dict[str, Any]) -> dict[str, Any]:
        """Compute derived values (boot timestamp) after each update.

        Mirrors the core integration: the boot timestamp is only
        recomputed when there is no previous value or the server
        restarted (uptime shrank), so the TIMESTAMP sensor state does not
        jitter by sub-second amounts on every poll.
        """
        seconds = (data.get("uptime") or {}).get("seconds")
        up_duration = timedelta(seconds=seconds) if seconds is not None else None
        uptime = None
        if up_duration is not None:
            previous = (self.data or {}).get("computed") or {}
            uptime = previous.get("uptime")
            if (
                uptime is None
                or (previous.get("uptime_duration") or up_duration) > up_duration
            ):
                uptime = utcnow() - up_duration
        data["computed"] = {"uptime_duration": up_duration, "uptime": uptime}
        return data
