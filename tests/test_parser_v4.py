"""Tests for the Glances v4 payload parser."""

import json
from pathlib import Path
from typing import Any

import pytest

from custom_components.glances_v5 import parser_v4

FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> dict[str, Any]:
    """Load a fixture payload."""
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture(name="v4_payload")
def fixture_v4_payload() -> dict[str, Any]:
    """The crafted Glances v4 /api/4/all fixture."""
    return load_fixture("v4_all.json")


@pytest.fixture(name="v4_data")
def fixture_v4_data(v4_payload: dict[str, Any]) -> dict[str, Any]:
    """Normalized output for the v4 fixture."""
    return parser_v4.parse_data(v4_payload)


def test_v4_fs(v4_data: dict[str, Any]) -> None:
    """fs: bare list unwrapped, GiB rounding (glances-api values)."""
    assert v4_data["fs"]["/ssl"] == {
        "disk_use": 30.7,
        "disk_use_percent": 6.7,
        "disk_size": 476.2,
        "disk_free": 426.5,
    }
    assert v4_data["fs"]["/media"]["disk_use_percent"] == 6.7


def test_v4_fs_filters_bind_mounted_files() -> None:
    """Only real directory mounts survive; bind-mounted files are dropped."""
    payload = {
        "fs": [
            {"mnt_point": "/ssl", "size": 100, "used": 50, "percent": 50.0},
            {"mnt_point": "/etc/hostname", "size": 100, "used": 50, "percent": 50.0},
            {
                "mnt_point": "/usr/lib/os-release",
                "size": 100,
                "used": 50,
                "percent": 50.0,
            },
            {
                "mnt_point": "/usr/bin/nvidia-smi",
                "size": 100,
                "used": 50,
                "percent": 50.0,
            },
        ]
    }
    data = parser_v4.parse_data(payload)
    assert list(data["fs"]) == ["/ssl"]


def test_v4_fs_file_only_server_falls_back_to_host() -> None:
    """A server reporting only bind-mounted files exposes one /host entry."""
    payload = {
        "fs": [
            {
                "mnt_point": "/etc/hostname",
                "device_name": "/dev/nvme0n1p2",
                "size": 100 * 1024**3,
                "used": 40 * 1024**3,
                "free": 60 * 1024**3,
                "percent": 40.0,
            },
            {
                "mnt_point": "/usr/bin/nvidia-smi",
                "device_name": "/dev/nvme0n1p2",
                "size": 100 * 1024**3,
                "used": 40 * 1024**3,
                "free": 60 * 1024**3,
                "percent": 40.0,
            },
        ]
    }
    data = parser_v4.parse_data(payload)
    assert list(data["fs"]) == ["/host"]
    assert data["fs"]["/host"]["disk_size"] == 100.0
    assert data["fs"]["/host"]["disk_use"] == 40.0
    assert data["fs"]["/host"]["disk_use_percent"] == 40.0


def test_v4_diskio_divides_counters(v4_data: dict[str, Any]) -> None:
    """diskio: v4 counters are divided by time_since_update."""
    # nvme0n1: time_since_update=1 -> rates equal the counters.
    assert v4_data["diskio"]["nvme0n1"] == {"read": 184320, "write": 23863296}
    # sda: 548864/142.235... -> 3859, 3691520/142.235... -> 25954.
    assert v4_data["diskio"]["sda"] == {"read": 3859, "write": 25954}


def test_v4_diskio_first_sample() -> None:
    """The first v4 sample after start has no rates (glances-api test)."""
    payload = {
        "diskio": [
            {
                "read_count": 442933,
                "write_count": 937984,
                "read_bytes": 15653558272,
                "write_bytes": 16872076288,
                "key": "disk_name",
                "disk_name": "nvme0n1",
            }
        ]
    }
    data = parser_v4.parse_data(payload)
    assert data["diskio"]["nvme0n1"] == {"read": None, "write": None}


def test_v4_mem(v4_data: dict[str, Any]) -> None:
    """mem: MiB rounding (glances-api values)."""
    assert v4_data["mem"] == {
        "memory_use_percent": 27.6,
        "memory_use": 1047.1,
        "memory_free": 2745.0,
    }


def test_v4_memswap(v4_data: dict[str, Any]) -> None:
    """memswap: GiB rounding."""
    assert v4_data["memswap"] == {
        "swap_use_percent": 33.3,
        "swap_use": 5.0,
        "swap_free": 10.0,
    }


def test_v4_load_and_processcount(v4_data: dict[str, Any]) -> None:
    """load (min15/min1/min5) and processcount mapping."""
    assert v4_data["load"] == {
        "processor_load": 3.5,
        "processor_load_1m": 1.5,
        "processor_load_5m": 2.5,
    }
    assert v4_data["processcount"] == {
        "process_running": 2,
        "process_total": 250,
        "process_thread": 1200,
        "process_sleeping": 200,
    }


def test_v4_cpu_from_quicklook(v4_data: dict[str, Any]) -> None:
    """cpu sensor comes from quicklook.cpu."""
    assert v4_data["cpu"] == {"cpu_use_percent": 10.6}


def test_v4_sensors(v4_data: dict[str, Any]) -> None:
    """sensors: {label: {type: value}} for all three type families."""
    assert v4_data["sensors"] == {
        "cpu_thermal 1": {"temperature_core": 59},
        "System Fan #0": {"fan_speed": 1200},
        "Battery 0": {"battery": 87},
    }


def test_v4_network(v4_data: dict[str, Any]) -> None:
    """network: v4 rate fields; speed bits/s -> decimal Gbit/s."""
    assert v4_data["network"]["eth0"] == {
        "is_up": True,
        "rx": 6377770.0,
        "tx": 41670.0,
        "speed": 1.0,  # 1048576000 bit/s
    }
    assert v4_data["network"]["lo"] == {
        "is_up": True,
        "rx": 0.0,
        "tx": 0.0,
        "speed": 0.0,
    }


def test_v4_containers(v4_data: dict[str, Any]) -> None:
    """containers: aggregates over active only; per-container incl. status."""
    assert v4_data["docker"] == {
        "docker_active": 2,
        "docker_cpu_use": 0.4,  # round(0.37484 + 0.0, 1)
        "docker_memory_use": 0.0,  # fixture containers expose no memory stats
    }
    assert v4_data["containers"]["container1"] == {
        "container_cpu_use": 0.4,
        "container_memory_use": None,  # stays None -> entity unavailable
        "container_status": "running",
    }
    assert v4_data["containers"]["container3"] == {
        "container_cpu_use": 0.0,
        "container_memory_use": None,
        "container_status": "exited",  # stopped containers are included
    }


def test_v4_containers_incomplete(v4_data: dict[str, Any]) -> None:
    """Containers without cpu/memory data still aggregate (glances-api test)."""
    # The fixture's container1/2 have memory={} and memory_usage=None;
    # aggregates coerce to 0 instead of crashing on None.
    assert v4_data["docker"]["docker_memory_use"] == 0.0


def test_v4_containers_memory_fallback() -> None:
    """Flat memory_usage is used when nested memory.usage is absent."""
    payload = {
        "containers": [
            {
                "name": "flat",
                "status": "running",
                "cpu": {"total": 1.0},
                "memory_usage": 104857600,  # 100 MiB
            }
        ]
    }
    data = parser_v4.parse_data(payload)
    assert data["containers"]["flat"]["container_memory_use"] == 100.0
    assert data["docker"]["docker_memory_use"] == 100.0


def test_v4_containers_healthy_is_active() -> None:
    """The "healthy" status (Glances 4.5+) counts as active."""
    payload = {
        "containers": [
            {"name": "a", "status": "healthy", "cpu": {"total": 2.0}},
            {"name": "b", "status": "exited", "cpu": {"total": 9.0}},
        ]
    }
    data = parser_v4.parse_data(payload)
    assert data["docker"]["docker_active"] == 1
    assert data["docker"]["docker_cpu_use"] == 2.0


def test_v4_raid_passthrough(
    v4_payload: dict[str, Any], v4_data: dict[str, Any]
) -> None:
    """raid (v4 only) is passed through keyed by device name."""
    assert v4_data["raid"] == v4_payload["raid"]
    assert v4_data["raid"]["md0"]["used"] == 2
    assert v4_data["raid"]["md1"]["available"] == 2


def test_v4_gpu(v4_data: dict[str, Any]) -> None:
    """gpu: glances-api label format and values."""
    assert v4_data["gpu"]["NVIDIA GeForce RTX 4080 (GPU 0)"] == {
        "temperature": 38,
        "mem": 13.333489176233513,
        "proc": 12,
        "fan_speed": 30,
    }
    assert v4_data["gpu"]["NVIDIA GeForce RTX 3080 (GPU 1)"]["fan_speed"] == 0


@pytest.mark.parametrize(
    ("value", "seconds"),
    [
        ("3 days, 10:25:20", 296720),
        ("10:25:20", 37520),
        ("1:01:01", 3661),
        ("0:00:05", 5),
        ("100 days, 0:00:00", 8640000),
        ("2:05:20.000123", 7520),  # SNMP path keeps microseconds
    ],
)
def test_v4_uptime_parsing(value: str, seconds: int) -> None:
    """str(timedelta) uptime strings normalize to seconds."""
    data = parser_v4.parse_data({"uptime": value})
    assert data["uptime"] == {"seconds": seconds}


def test_v4_uptime_unparseable() -> None:
    """An unrecognized uptime format is omitted (with a log warning)."""
    data = parser_v4.parse_data({"uptime": "soon (maybe)"})
    assert "uptime" not in data


def test_v4_empty_payload() -> None:
    """An empty payload normalizes to an empty dict (no crash)."""
    assert parser_v4.parse_data({}) == {}


def test_v4_wrong_types_are_ignored() -> None:
    """Non-list/non-dict plugin payloads are ignored defensively."""
    payload = {
        "fs": {"not": "a list"},
        "mem": "broken",
        "network": [None, {"interface_name": "eth0", "speed": "fast"}],
    }
    data = parser_v4.parse_data(payload)
    assert "fs" not in data
    assert "mem" not in data
    assert data["network"]["eth0"] == {
        "is_up": None,
        "rx": None,
        "tx": None,
        "speed": None,
    }
