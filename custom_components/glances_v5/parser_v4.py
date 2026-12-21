"""Normalize a Glances v4 ``/api/4/all`` payload into sensor data.

Port of ``glances_api.get_ha_sensor_data()`` (home-assistant-ecosystem
python-glances-api 0.11.0, the version used by Home Assistant's core
``glances`` integration), restricted to the v4 code paths and to the
sensor set this integration exposes.  The v4-specific bits:

* ``diskio`` ``read_bytes``/``write_bytes`` are cumulative counters that
  must be divided by ``time_since_update`` (the first sample after a
  server start has neither and yields ``None`` rates);
* containers come from the v4 docker plugin as a bare list with nested
  ``cpu.total`` / ``memory.usage`` (plus a flat ``memory_usage`` that
  may be ``None``);
* ``network`` rates are ``bytes_recv_rate_per_sec`` /
  ``bytes_sent_rate_per_sec`` and link speed (``speed``) is bits/s;
* ``uptime`` is a duration *string* (``str(timedelta)``), normalized to
  ``{"seconds": ...}`` like the v5 parser;
* the ``raid`` plugin exists only on v4 (removed in v5) and is passed
  through keyed by device name (pymdstat layout, which already carries
  the ``used``/``available`` counts the core sensors read).

Link speed normalizes to decimal Gbit/s on both versions (glances-api's
``/ 1024**3`` convention is not carried over).  Deliberately not carried
over from glances-api master: ``percpu``, ``amps`` and ``containerslist``
(not part of the core sensor set).  Missing values stay ``None`` (→
"unavailable" entities) instead of being coerced to ``0``.

The module imports nothing from Home Assistant.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from .mounts import resolve_filesystems

_LOGGER = logging.getLogger(__name__)

GIBIBYTE = 1024**3
MEBIBYTE = 1024**2

# str(timedelta) forms: "3 days, 10:25:20", "10:25:20", "1:01:01"; the
# SNMP uptime path may keep microseconds ("10:25:20.000123").
_UPTIME_RE = re.compile(
    r"^(?:(?P<days>\d+)\s*days?,?\s*)?"
    r"(?:(?P<hours>\d+):)?"
    r"(?P<minutes>\d+):(?P<seconds>\d+)"
    r"(?:\.\d+)?$"
)


def _as_list(value: Any) -> list[dict[str, Any]]:
    """Return ``value`` as a list of dicts (v4 collection payloads)."""
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _scalar(payload: dict[str, Any], plugin: str) -> dict[str, Any]:
    """Return a v4 scalar-plugin payload (flat dict), or ``{}``."""
    plugin_data = payload.get(plugin)
    return plugin_data if isinstance(plugin_data, dict) else {}


def _gib(value: float | None) -> float | None:
    """Bytes → GiB, rounded like the core integration (1 decimal)."""
    return round(value / GIBIBYTE, 1) if value is not None else None


def _mib(value: float | None) -> float | None:
    """Bytes → MiB, rounded like the core integration (1 decimal)."""
    return round(value / MEBIBYTE, 1) if value is not None else None


def _is_active(container: dict[str, Any]) -> bool:
    """True when the container counts as running.

    Mirrors glances-api: lowercase ``status`` (v4/v5) with a ``Status``
    fallback, and the ``healthy`` state added in Glances 4.5.
    """
    status = container.get("status") or container.get("Status")
    return status in ("running", "healthy")


def _parse_uptime_seconds(value: str) -> int | None:
    """Convert a ``str(timedelta)`` uptime into whole seconds.

    Returns ``None`` for unrecognized formats.
    """
    match = _UPTIME_RE.match(value.strip())
    if not match:
        return None
    parts = match.groupdict()
    return (
        int(parts["days"] or 0) * 86400
        + int(parts["hours"] or 0) * 3600
        + int(parts["minutes"]) * 60
        + int(parts["seconds"])
    )


def _container_cpu(container: dict[str, Any]) -> float | None:
    """v4 container CPU percent (nested ``cpu.total``)."""
    cpu = container.get("cpu")
    if isinstance(cpu, dict) and isinstance(cpu.get("total"), (int, float)):
        return cpu["total"]
    return None


def _container_memory_bytes(container: dict[str, Any]) -> float | None:
    """v4 container memory usage in bytes.

    Prefers the nested ``memory.usage`` (what glances-api uses); falls
    back to the flat ``memory_usage`` field.  Returns ``None`` when
    neither is available (e.g. stopped containers or engines without
    memory stats) — callers decide how to present that.
    """
    memory = container.get("memory")
    if isinstance(memory, dict):
        usage = memory.get("usage")
        if isinstance(usage, (int, float)):
            return usage
    usage = container.get("memory_usage")
    if isinstance(usage, (int, float)):
        return usage
    return None


def parse_data(payload: dict[str, Any]) -> dict[str, Any]:
    """Normalize a Glances v4 ``/api/4/all`` payload.

    Returns the version-agnostic sensor dict consumed by the coordinator
    and ``sensor.py``; plugin data that is missing, disabled or empty is
    omitted entirely (mirroring glances-api's behavior).
    """
    data: dict[str, Any] = {}

    # --- filesystems
    # Bare list on v4; same field names as v5.  Bind-mounted files are
    # dropped; a server reporting only files falls back to one "/host"
    # entry per unique underlying filesystem — see the mounts module.
    fs: dict[str, Any] = {}
    for mnt_point, disk in resolve_filesystems(_as_list(payload.get("fs"))).items():
        size = disk.get("size") or 0
        used = disk.get("used") or 0
        # Same fallback as glances-api: a missing/zero "free" is derived.
        free = disk.get("free") or (size - used)
        fs[mnt_point] = {
            "disk_use": _gib(used),
            "disk_use_percent": disk.get("percent"),
            "disk_size": _gib(size),
            "disk_free": _gib(free),
        }
    if fs:
        data["fs"] = fs

    # --- disk I/O
    # Counters must be divided by time_since_update to get rates.
    diskio: dict[str, Any] = {}
    for disk in _as_list(payload.get("diskio")):
        disk_name = disk.get("disk_name")
        if not disk_name:
            continue
        read = write = None
        # The first sample after a server start has no time_since_update
        # (nothing to difference against); rates stay None.
        if time_since_update := disk.get("time_since_update"):
            read_bytes = disk.get("read_bytes")
            write_bytes = disk.get("write_bytes")
            if isinstance(read_bytes, (int, float)):
                read = round(read_bytes / time_since_update)
            if isinstance(write_bytes, (int, float)):
                write = round(write_bytes / time_since_update)
        diskio[disk_name] = {"read": read, "write": write}
    if diskio:
        data["diskio"] = diskio

    # --- memory / swap
    if mem := _scalar(payload, "mem"):
        data["mem"] = {
            "memory_use_percent": mem.get("percent"),
            "memory_use": _mib(mem.get("used")),
            "memory_free": _mib(mem.get("free")),
        }
    if memswap := _scalar(payload, "memswap"):
        data["memswap"] = {
            "swap_use_percent": memswap.get("percent"),
            "swap_use": _gib(memswap.get("used")),
            "swap_free": _gib(memswap.get("free")),
        }

    # --- load / processes
    if load := _scalar(payload, "load"):
        data["load"] = {
            "processor_load": load.get("min15"),
            "processor_load_1m": load.get("min1"),
            "processor_load_5m": load.get("min5"),
        }
    if processcount := _scalar(payload, "processcount"):
        data["processcount"] = {
            "process_running": processcount.get("running"),
            "process_total": processcount.get("total"),
            "process_thread": processcount.get("thread"),
            "process_sleeping": processcount.get("sleeping"),
        }

    # --- cpu
    if (cpu_use := _scalar(payload, "quicklook").get("cpu")) is not None:
        data["cpu"] = {"cpu_use_percent": cpu_use}

    # --- hardware sensors
    sensors: dict[str, Any] = {}
    for sensor in _as_list(payload.get("sensors")):
        label = sensor.get("label")
        sensor_type = sensor.get("type")
        if not label or not sensor_type:
            continue
        sensors[label] = {sensor_type: sensor.get("value")}
    if sensors:
        data["sensors"] = sensors

    # --- network
    # v4 rates are already bytes/second; "speed" is the link capacity in
    # bits/s (glances multiplies psutil's Mbit/s by 1048576).  Normalized
    # to decimal Gbit/s — glances-api's round(speed / 1024**3, 1) is not
    # carried over.
    network: dict[str, Any] = {}
    for interface in _as_list(payload.get("network")):
        interface_name = interface.get("interface_name")
        if not interface_name:
            continue
        speed = interface.get("speed")
        network[interface_name] = {
            "is_up": interface.get("is_up"),
            "rx": interface.get("bytes_recv_rate_per_sec"),
            "tx": interface.get("bytes_sent_rate_per_sec"),
            "speed": (
                round(speed / 10**9, 1) if isinstance(speed, (int, float)) else None
            ),
        }
    if network:
        data["network"] = network

    # --- containers
    # v4 docker plugin: bare list; aggregates cover active containers only
    # (core parity), the per-container dict includes every container so a
    # status sensor can report stopped containers too.
    containers = _as_list(payload.get("containers"))
    if containers:
        active = [container for container in containers if _is_active(container)]
        data["docker"] = {
            "docker_active": len(active),
            "docker_cpu_use": round(
                sum((_container_cpu(container) or 0) for container in active), 1
            ),
            "docker_memory_use": _mib(
                sum((_container_memory_bytes(container) or 0) for container in active)
            ),
        }
        per_container: dict[str, Any] = {}
        for container in containers:
            name = container.get("name")
            if not name:
                continue
            cpu = _container_cpu(container)
            per_container[name] = {
                "container_cpu_use": round(cpu, 1) if cpu is not None else None,
                "container_memory_use": _mib(_container_memory_bytes(container)),
                "container_status": container.get("status") or container.get("Status"),
            }
        data["containers"] = per_container

    # --- raid
    # v4 only (the plugin was removed in v5).  pymdstat returns a dict keyed
    # by device name carrying status/used/available/components — passed
    # through as-is, like glances-api and the core integration expect.
    if isinstance(raid := payload.get("raid"), dict) and raid:
        data["raid"] = raid

    # --- gpu
    # Bare list; same fields as v5.  Missing values stay None (→ entity
    # unavailable) instead of glances-api's 0 defaults.
    gpu: dict[str, Any] = {}
    for sensor in _as_list(payload.get("gpu")):
        name = sensor.get("name")
        gpu_id = sensor.get("gpu_id")
        if name is None or gpu_id is None:
            continue
        gpu[f"{name} (GPU {gpu_id})"] = {
            "temperature": sensor.get("temperature"),
            "mem": sensor.get("mem"),
            "proc": sensor.get("proc"),
            "fan_speed": sensor.get("fan_speed"),
        }
    if gpu:
        data["gpu"] = gpu

    # --- uptime
    # v4 reports uptime as a duration string (str(timedelta)); normalize to
    # {"seconds": ...} so the coordinator can treat v4/v5 identically.
    if isinstance(uptime := payload.get("uptime"), str) and uptime:
        seconds = _parse_uptime_seconds(uptime)
        if seconds is None:
            _LOGGER.warning("Could not parse Glances v4 uptime %r", uptime)
        else:
            data["uptime"] = {"seconds": seconds}

    return data
