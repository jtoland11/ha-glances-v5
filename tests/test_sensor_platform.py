"""End-to-end sensor platform tests with a stubbed Glances client.

Sets up a real config entry against the stubbed client (no network), so
the coordinator, parsers and sensor entities are exercised together —
including entity naming, unique ids, the device registry entry and the
unavailable-state logic.
"""

from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from homeassistant.util.dt import utcnow
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.glances_v5.const import DOMAIN

GiB = 1024**3
MiB = 1024**2

V5_PAYLOAD: dict[str, Any] = {
    "fs": {
        "_key": "mnt_point",
        "data": [
            {
                "mnt_point": "/",
                "size": 100 * GiB,
                "used": 50 * GiB,
                "free": 50 * GiB,
                "percent": 50.0,
            }
        ],
    },
    "diskio": {
        "_key": "disk_name",
        # Values chosen so the suggested display unit (MB/s, decimal)
        # converts to clean numbers: 2e6 B/s -> 2.0 MB/s.
        "data": [
            {"disk_name": "sda", "read_bytes": 2000000.0, "write_bytes": 4000000.0}
        ],
    },
    "mem": {"percent": 42.0, "used": 2 * GiB, "free": 3 * GiB, "total": 5 * GiB},
    "memswap": {"percent": 0.0, "used": 0, "free": 8 * GiB, "total": 8 * GiB},
    "load": {"min1": 1.0, "min5": 2.0, "min15": 3.0},
    "processcount": {"running": 1, "total": 100, "thread": 500, "sleeping": 90},
    "quicklook": {"cpu": 12.5},
    "sensors": {
        "_key": "label",
        "data": [{"label": "coretemp", "type": "temperature_core", "value": 55}],
    },
    "network": {
        "_key": "interface_name",
        "data": [
            {
                "interface_name": "eth0",
                "is_up": True,
                # Suggested display unit is Mbit/s (decimal): 1.25e6 B/s
                # -> 10.0 Mbit/s, 250e3 B/s -> 2.0 Mbit/s.
                "bytes_recv": 1250000.0,
                "bytes_sent": 250000.0,
                "bytes_speed_rate_per_sec": 125000000.0,  # 1 Gbit/s
            }
        ],
    },
    "containers": {
        "_key": "name",
        "data": [
            {
                "name": "web",
                "status": "running",
                "cpu_percent": 5.0,
                "memory_usage": 100 * MiB,
            },
            {
                "name": "cron",
                "status": "exited",
                "cpu_percent": 0.0,
                "memory_usage": None,
            },
        ],
    },
    "gpu": {
        "_key": "gpu_id",
        "data": [
            {
                "gpu_id": 0,
                "name": "TestGPU",
                "proc": 10,
                "mem": 20,
                "temperature": 40,
                "fan_speed": 30,
            }
        ],
    },
    "uptime": {"seconds": 7200},
    "system": {"hr_name": "TestOS 1.0"},
}

# fs(4) + diskio(2) + mem(3) + memswap(3) + load(3) + processcount(4) +
# cpu(1) + sensors(1) + docker(3) + containers(2x3) + gpu(4) + network(4)
# + computed uptime(1)
EXPECTED_ENTITY_COUNT = 39


async def _setup(hass, stub_client) -> MockConfigEntry:
    """Set up a config entry backed by the stub client."""
    stub_client.payload = V5_PAYLOAD
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_HOST: "glances.test", CONF_PORT: 61208},
        unique_id="glances.test:61208",
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    return entry


def _entities_by_unique_id(hass, entry) -> dict[str, Any]:
    registry = er.async_get(hass)
    return {
        entity.unique_id: entity
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
    }


def _state(hass, by_unique_id: dict[str, Any], unique_id: str) -> str:
    entity = by_unique_id[unique_id]
    state = hass.states.get(entity.entity_id)
    assert state is not None, f"no state for {unique_id}"
    return state.state


async def test_entity_set_and_values(hass, enable_custom_integrations, stub_client):
    """The full entity set is created with the expected values."""
    entry = await _setup(hass, stub_client)
    by_uid = _entities_by_unique_id(hass, entry)
    prefix = entry.entry_id

    assert len(by_uid) == EXPECTED_ENTITY_COUNT

    # Unlabelled sensors (core parity keys).
    assert _state(hass, by_uid, f"{prefix}-memory_use_percent") == "42.0"
    assert _state(hass, by_uid, f"{prefix}-memory_use") == "2048.0"
    assert _state(hass, by_uid, f"{prefix}-memory_free") == "3072.0"
    assert _state(hass, by_uid, f"{prefix}-swap_use_percent") == "0.0"
    assert _state(hass, by_uid, f"{prefix}-swap_free") == "8.0"
    assert _state(hass, by_uid, f"{prefix}-processor_load") == "3.0"
    assert _state(hass, by_uid, f"{prefix}-processor_load_1m") == "1.0"
    assert _state(hass, by_uid, f"{prefix}-processor_load_5m") == "2.0"
    assert _state(hass, by_uid, f"{prefix}-process_running") == "1"
    assert _state(hass, by_uid, f"{prefix}-process_total") == "100"
    assert _state(hass, by_uid, f"{prefix}-process_thread") == "500"
    assert _state(hass, by_uid, f"{prefix}-process_sleeping") == "90"
    assert _state(hass, by_uid, f"{prefix}-cpu_use_percent") == "12.5"

    # Labelled sensors: "<entry_id>-<label>-<key>".
    assert _state(hass, by_uid, f"{prefix}-/-disk_use_percent") == "50.0"
    assert _state(hass, by_uid, f"{prefix}-/-disk_use") == "50.0"
    assert _state(hass, by_uid, f"{prefix}-/-disk_free") == "50.0"
    assert _state(hass, by_uid, f"{prefix}-sda-read") == "2.0"
    assert _state(hass, by_uid, f"{prefix}-sda-write") == "4.0"
    assert _state(hass, by_uid, f"{prefix}-coretemp-temperature_core") == "55"
    assert _state(hass, by_uid, f"{prefix}-eth0-rx") == "10.0"
    assert _state(hass, by_uid, f"{prefix}-eth0-tx") == "2.0"
    assert _state(hass, by_uid, f"{prefix}-eth0-speed") == "1.0"
    assert _state(hass, by_uid, f"{prefix}-TestGPU (GPU 0)-temperature") == "40"
    assert _state(hass, by_uid, f"{prefix}-TestGPU (GPU 0)-fan_speed") == "30"

    # Container aggregates (active only: "web") + per-container entities.
    assert _state(hass, by_uid, f"{prefix}-docker_active") == "1"
    assert _state(hass, by_uid, f"{prefix}-docker_cpu_use") == "5.0"
    assert _state(hass, by_uid, f"{prefix}-docker_memory_use") == "100.0"
    assert _state(hass, by_uid, f"{prefix}-web-container_cpu_use") == "5.0"
    assert _state(hass, by_uid, f"{prefix}-web-container_memory_use") == "100.0"
    assert _state(hass, by_uid, f"{prefix}-web-container_status") == "running"
    assert _state(hass, by_uid, f"{prefix}-cron-container_status") == "exited"
    # cron has no memory data -> sensor unavailable.
    assert _state(hass, by_uid, f"{prefix}-cron-container_memory_use") == "unavailable"

    # network is_up renders as a state (boolean -> "True"/"true").
    is_up_state = _state(hass, by_uid, f"{prefix}-eth0-is_up")
    assert is_up_state.lower() in ("true", "on")


async def test_uptime_timestamp(hass, enable_custom_integrations, stub_client):
    """The uptime sensor is a TIMESTAMP ~now minus the reported seconds."""
    entry = await _setup(hass, stub_client)
    by_uid = _entities_by_unique_id(hass, entry)

    state = hass.states.get(by_uid[f"{entry.entry_id}-uptime"].entity_id)
    assert state is not None
    boot = utcnow() - timedelta(seconds=7200)
    state_boot = dt_util.parse_datetime(state.state)
    assert state_boot is not None
    assert abs((state_boot - boot).total_seconds()) < 10


async def test_device_registry_entry(hass, enable_custom_integrations, stub_client):
    """One device per entry: name=host, manufacturer=Glances, model=hr_name."""
    entry = await _setup(hass, stub_client)
    registry = dr.async_get(hass)
    device = registry.async_get_device(identifiers={(DOMAIN, entry.entry_id)})
    assert device is not None
    assert device.name == "glances.test"
    assert device.manufacturer == "Glances"
    assert device.model == "TestOS 1.0"


async def test_entities_go_unavailable_when_plugin_disappears(
    hass, enable_custom_integrations, stub_client
):
    """Data that vanishes on the server marks its entities unavailable."""
    entry = await _setup(hass, stub_client)
    by_uid = _entities_by_unique_id(hass, entry)
    fs_entity = by_uid[f"{entry.entry_id}-/-disk_use_percent"]

    # Next poll: the fs plugin is gone (e.g. disabled server-side).
    stub_client.payload = {k: v for k, v in V5_PAYLOAD.items() if k != "fs"}
    await entry.runtime_data.async_request_refresh()
    await hass.async_block_till_done()

    assert hass.states.get(fs_entity.entity_id).state == "unavailable"
    # Other sensors keep working.
    assert (
        hass.states.get(by_uid[f"{entry.entry_id}-memory_use_percent"].entity_id).state
        == "42.0"
    )
