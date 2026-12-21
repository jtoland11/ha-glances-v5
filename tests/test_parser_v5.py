"""Tests for the Glances v5 payload parser."""

import json
from pathlib import Path
from typing import Any

from custom_components.glances_v5 import parser_v5

FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> dict[str, Any]:
    """Load a captured/fixture payload."""
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_v5_fixture() -> None:
    """Parse the captured live Glances 5.0.0 /api/5/all payload."""
    payload = load_fixture("v5_all.json")
    data = parser_v5.parse_data(payload)

    # fs: every mount point in this capture is a bind-mounted *file*
    # (the Glances server runs inside a container: NVIDIA driver files,
    # /etc/hostname, os-release, the Glances config) — all from the one
    # underlying filesystem.  The parser drops the file noise and falls
    # back to a single "/host" entry carrying those stats (v0.1.6).
    assert list(data["fs"]) == ["/host"]
    disk = payload["fs"]["data"][0]
    normalized = data["fs"]["/host"]
    assert normalized["disk_use"] == round(disk["used"] / 1024**3, 1)
    assert normalized["disk_size"] == round(disk["size"] / 1024**3, 1)
    assert normalized["disk_free"] == round(disk["free"] / 1024**3, 1)
    assert normalized["disk_use_percent"] == disk["percent"]

    # diskio: v5 rates are already bytes/s — NOT divided by time_since_update.
    for disk in payload["diskio"]["data"]:
        normalized = data["diskio"][disk["disk_name"]]
        assert normalized["read"] == round(disk["read_bytes"])
        assert normalized["write"] == round(disk["write_bytes"])

    # mem / memswap / load / processcount.
    assert data["mem"]["memory_use_percent"] == payload["mem"]["percent"]
    assert data["mem"]["memory_use"] == round(payload["mem"]["used"] / 1024**2, 1)
    assert data["mem"]["memory_free"] == round(payload["mem"]["free"] / 1024**2, 1)
    assert data["memswap"]["swap_use_percent"] == payload["memswap"]["percent"]
    assert data["memswap"]["swap_use"] == round(payload["memswap"]["used"] / 1024**3, 1)
    assert data["memswap"]["swap_free"] == round(
        payload["memswap"]["free"] / 1024**3, 1
    )
    assert data["load"]["processor_load"] == payload["load"]["min15"]
    assert data["load"]["processor_load_1m"] == payload["load"]["min1"]
    assert data["load"]["processor_load_5m"] == payload["load"]["min5"]
    assert data["processcount"]["process_running"] == payload["processcount"]["running"]
    assert data["processcount"]["process_total"] == payload["processcount"]["total"]
    assert data["processcount"]["process_thread"] == payload["processcount"]["thread"]
    assert (
        data["processcount"]["process_sleeping"] == payload["processcount"]["sleeping"]
    )

    # cpu comes from quicklook when available.
    assert data["cpu"]["cpu_use_percent"] == payload["quicklook"]["cpu"]

    # sensors: {label: {type: value}}.
    assert len(data["sensors"]) == len(payload["sensors"]["data"])
    for sensor in payload["sensors"]["data"]:
        assert data["sensors"][sensor["label"]] == {sensor["type"]: sensor["value"]}

    # network: bytes_recv/bytes_sent rates, link capacity -> decimal Gbit/s.
    for interface in payload["network"]["data"]:
        normalized = data["network"][interface["interface_name"]]
        assert normalized["is_up"] == interface["is_up"]
        assert normalized["rx"] == interface["bytes_recv"]
        assert normalized["tx"] == interface["bytes_sent"]
        speed = interface["bytes_speed_rate_per_sec"]
        assert normalized["speed"] == round(speed * 8 / 10**9, 1)

    # gpu: glances-api label format; null temperature/fan_speed stay None.
    for sensor in payload["gpu"]["data"]:
        label = f"{sensor['name']} (GPU {sensor['gpu_id']})"
        normalized = data["gpu"][label]
        assert normalized["temperature"] == sensor["temperature"]
        assert normalized["mem"] == sensor["mem"]
        assert normalized["proc"] == sensor["proc"]
        assert normalized["fan_speed"] == sensor["fan_speed"]

    # uptime normalized to seconds.
    assert data["uptime"] == {"seconds": payload["uptime"]["seconds"]}

    # The capture host has no containers and no RAID: empty/absent plugins
    # are omitted entirely (glances-api parity).
    assert payload["containers"]["data"] == []
    assert "docker" not in data
    assert "containers" not in data
    assert "raid" not in data


def test_v5_fs_filters_bind_mounted_files() -> None:
    """Only real directory mounts survive; bind-mounted files are dropped."""
    payload = {
        "fs": {
            "_key": "mnt_point",
            "data": [
                {
                    "mnt_point": "/ssl",
                    "size": 100 * 1024**3,
                    "used": 50 * 1024**3,
                    "free": 50 * 1024**3,
                    "percent": 50.0,
                },
                {"mnt_point": "/etc/hostname", "size": 1, "used": 1, "percent": 1.0},
                {
                    "mnt_point": "/usr/lib/os-release",
                    "size": 1,
                    "used": 1,
                    "percent": 1.0,
                },
                {
                    "mnt_point": "/usr/bin/nvidia-smi",
                    "size": 1,
                    "used": 1,
                    "percent": 1.0,
                },
            ],
        }
    }
    data = parser_v5.parse_data(payload)
    assert list(data["fs"]) == ["/ssl"]
    assert data["fs"]["/ssl"]["disk_use_percent"] == 50.0
    assert data["fs"]["/ssl"]["disk_size"] == round(100 * 1024**3 / 1024**3, 1)


def test_v5_fs_file_only_server_falls_back_to_host() -> None:
    """A server reporting only bind-mounted files exposes one /host entry."""
    payload = {
        "fs": {
            "_key": "mnt_point",
            "data": [
                {
                    "mnt_point": "/etc/hostname",
                    "device_name": "/dev/sda1",
                    "size": 100 * 1024**3,
                    "used": 25 * 1024**3,
                    "free": 75 * 1024**3,
                    "percent": 25.0,
                },
                {
                    "mnt_point": "/etc/hosts",
                    "device_name": "/dev/sda1",
                    "size": 100 * 1024**3,
                    "used": 25 * 1024**3,
                    "free": 75 * 1024**3,
                    "percent": 25.0,
                },
            ],
        }
    }
    data = parser_v5.parse_data(payload)
    assert list(data["fs"]) == ["/host"]
    assert data["fs"]["/host"]["disk_size"] == 100.0
    assert data["fs"]["/host"]["disk_use"] == 25.0
    assert data["fs"]["/host"]["disk_free"] == 75.0
    assert data["fs"]["/host"]["disk_use_percent"] == 25.0


def test_v5_containers() -> None:
    """Synthetic v5 containers payload (the live capture had none)."""
    payload = {
        "containers": {
            "_key": "name",
            "_levels": {},
            "data": [
                {
                    "name": "web",
                    "status": "running",
                    "cpu_percent": 12.34,
                    "memory_usage": 104857600,  # 100 MiB
                    "memory_percent": 2.5,
                    "engine": "docker",
                },
                {
                    "name": "worker",
                    "status": "healthy",
                    "cpu_percent": 1.0,
                    "memory_usage": 52428800,  # 50 MiB
                    "engine": "podman",
                },
                {
                    "name": "old-job",
                    "status": "exited",
                    "cpu_percent": 0.0,
                    "memory_usage": None,
                    "engine": "docker",
                },
            ],
            "time_since_update": 1.0,
        }
    }
    data = parser_v5.parse_data(payload)

    # Aggregates: active only ("running" + "healthy"), core parity keys.
    assert data["docker"] == {
        "docker_active": 2,
        "docker_cpu_use": 13.3,  # round(12.34 + 1.0, 1)
        "docker_memory_use": 150.0,  # (100 + 50) MiB
    }

    # Per-container: every container, including stopped ones, with status.
    assert data["containers"]["web"] == {
        "container_cpu_use": 12.3,
        "container_memory_use": 100.0,
        "container_status": "running",
    }
    assert data["containers"]["worker"]["container_status"] == "healthy"
    assert data["containers"]["old-job"] == {
        "container_cpu_use": 0.0,
        "container_memory_use": None,  # stays None -> entity unavailable
        "container_status": "exited",
    }


def test_v5_cpu_fallback_without_quicklook() -> None:
    """v5 cpu plugin "total" is used when quicklook is unavailable."""
    data = parser_v5.parse_data({"cpu": {"total": 42.0, "_levels": {}}})
    assert data["cpu"] == {"cpu_use_percent": 42.0}


def test_v5_missing_uptime_seconds() -> None:
    """An uptime payload without "seconds" is omitted."""
    data = parser_v5.parse_data({"uptime": {"time_since_update": 1.0}})
    assert "uptime" not in data


def test_v5_empty_payload() -> None:
    """An empty payload normalizes to an empty dict (no crash)."""
    assert parser_v5.parse_data({}) == {}


def test_v5_malformed_items_are_skipped() -> None:
    """Non-dict items and missing keys inside envelopes are skipped."""
    payload = {
        "fs": {"_key": "mnt_point", "data": [{"mnt_point": "/"}, "junk", {}]},
        "sensors": {"data": [{"label": "x"}, {"type": "temperature_core"}]},
    }
    data = parser_v5.parse_data(payload)
    assert list(data["fs"]) == ["/"]
    assert "sensors" not in data
