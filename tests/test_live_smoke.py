"""Live smoke test against a real Glances server (opt-in).

Runs the full integration stack (config entry -> coordinator -> parsers
-> sensor entities -> device registry) against a live Glances v4/v5
server using the real API client.  Skipped automatically when no server
is reachable, so it is safe to keep in the suite (and in CI).

Target defaults to ``127.0.0.1:61208``; override with::

    GLANCES_SMOKE_HOST=192.0.2.21 pytest tests/test_live_smoke.py
    GLANCES_SMOKE_PORT=61209 pytest tests/test_live_smoke.py
"""

import os
import socket
from contextlib import closing

import pytest
import pytest_socket
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.glances_v5.const import DOMAIN

SMOKE_HOST = os.environ.get("GLANCES_SMOKE_HOST", "127.0.0.1")
SMOKE_PORT = int(os.environ.get("GLANCES_SMOKE_PORT", "61208"))


def _reachable(host: str, port: int) -> bool:
    """True when something accepts connections on host:port."""
    try:
        with closing(socket.create_connection((host, port), timeout=2)):
            return True
    except OSError:
        return False


pytestmark = pytest.mark.skipif(
    not _reachable(SMOKE_HOST, SMOKE_PORT),
    reason=f"no Glances server reachable at {SMOKE_HOST}:{SMOKE_PORT}",
)


async def test_live_smoke(
    hass, enable_custom_integrations, socket_enabled, get_entry_device
) -> None:
    """Set up against the live server and sanity-check the result."""
    # phcc restricts socket connections to 127.0.0.1; allow the smoke
    # target as well (plus both loopback stacks in case it is a name).
    pytest_socket.socket_allow_hosts([SMOKE_HOST, "127.0.0.1", "::1"])

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_HOST: SMOKE_HOST, CONF_PORT: SMOKE_PORT},
        unique_id=f"{SMOKE_HOST}:{SMOKE_PORT}",
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED

    coordinator = entry.runtime_data
    # Version auto-detection worked against the real server.
    assert coordinator.client.api_version in (4, 5)
    assert coordinator.data

    registry = er.async_get(hass)
    entities = er.async_entries_for_config_entry(registry, entry.entry_id)
    # A Glances server with the default plugin set yields dozens of
    # entities; require a healthy minimum.
    assert len(entities) > 10

    def state_for(suffix: str) -> str | None:
        for entity in entities:
            if entity.unique_id.endswith(suffix):
                state = hass.states.get(entity.entity_id)
                return state.state if state else None
        return None

    # Memory usage percent is a sane percentage.
    mem_percent = state_for("-memory_use_percent")
    assert mem_percent is not None
    assert 0.0 <= float(mem_percent) <= 100.0

    # The uptime TIMESTAMP sensor produced a timestamp.
    uptime_state = state_for("-uptime")
    assert uptime_state is not None
    assert "T" in uptime_state

    # Filesystem sensors exist whenever the server reports at least one
    # real mount point.  A containerized Glances that only sees
    # bind-mounted files may legitimately report none — the parser
    # filters that noise out (see the mounts module).
    if coordinator.data.get("fs"):
        assert any("-disk_use_percent" in entity.unique_id for entity in entities), (
            "no filesystem sensors found despite fs data"
        )

    # One device per entry, named after the host, with the model from
    # system.hr_name when the server reports one.
    device = get_entry_device(dr.async_get(hass), entry)
    assert device is not None
    assert device.name == SMOKE_HOST
    assert device.manufacturer == "Glances"
