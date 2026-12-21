"""Normalize a Glances v5 ``/api/5/all`` payload into sensor data.

Glances 5 changed the REST API in several breaking ways (see ``api`` for
the full story).  The ones that matter here:

* collection plugins (``fs``, ``diskio``, ``sensors``, ``gpu``, ``network``,
  ``containers``, ...) answer with an envelope::

      {"_key": <primary key>, "_levels": {...}, "data": [...],
       "time_since_update": ...}

  instead of a bare list;
* ``diskio`` ``read_bytes``/``write_bytes`` and ``network`` ``bytes_recv``/
  ``bytes_sent`` are already rates (bytes/second) — v4 required dividing
  counters by ``time_since_update``;
* container fields were flattened and renamed (``cpu.total`` →
  ``cpu_percent``, ``memory.usage`` → ``memory_usage``);
* the ``raid`` plugin was removed.

:func:`parse_data` maps the payload onto the same normalized shape
:mod:`parser_v4` produces, so the coordinator and the sensor platform are
version-agnostic.  Missing values are preserved as ``None`` (which maps to
"unavailable" entities) instead of being coerced to ``0``.

The module imports nothing from Home Assistant.
"""

from __future__ import annotations

import logging
from typing import Any

from .mounts import resolve_filesystems

_LOGGER = logging.getLogger(__name__)

GIBIBYTE = 1024**3
MEBIBYTE = 1024**2


def _scalar(payload: dict[str, Any], plugin: str) -> dict[str, Any]:
    """Return a v5 scalar-plugin payload (flat dict), or ``{}``."""
    plugin_data = payload.get(plugin)
    return plugin_data if isinstance(plugin_data, dict) else {}


def _items(payload: dict[str, Any], plugin: str) -> list[dict[str, Any]]:
    """Return the items of a v5 collection-plugin envelope."""
    plugin_data = payload.get(plugin)
    if not isinstance(plugin_data, dict):
        return []
    data = plugin_data.get("data")
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, dict)]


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


def parse_data(payload: dict[str, Any]) -> dict[str, Any]:
    """Normalize a Glances v5 ``/api/5/all`` payload.

    Returns the version-agnostic sensor dict consumed by the coordinator
    and ``sensor.py``; plugin data that is missing, disabled or empty is
    omitted entirely (mirroring glances-api's behavior).
    """
    data: dict[str, Any] = {}

    # --- filesystems
    # v5 keeps the v4 field names (mnt_point/size/used/free/percent) but
    # wraps the list in a collection envelope.  Bind-mounted files are
    # dropped; a server reporting only files falls back to one "/host"
    # entry per unique underlying filesystem — see the mounts module.
    fs: dict[str, Any] = {}
    for mnt_point, disk in resolve_filesystems(_items(payload, "fs")).items():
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
    # v5 rates are already bytes/second; v4 required dividing counters by
    # time_since_update.
    diskio: dict[str, Any] = {}
    for disk in _items(payload, "diskio"):
        disk_name = disk.get("disk_name")
        if not disk_name:
            continue
        read = disk.get("read_bytes")
        write = disk.get("write_bytes")
        diskio[disk_name] = {
            "read": round(read) if read is not None else None,
            "write": round(write) if write is not None else None,
        }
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
    # quicklook.cpu exists on v4 and v5; v5 also has a full cpu plugin
    # whose "total" is used as a fallback when quicklook is unavailable.
    if (cpu_use := _scalar(payload, "quicklook").get("cpu")) is not None:
        data["cpu"] = {"cpu_use_percent": cpu_use}
    elif (cpu_total := _scalar(payload, "cpu").get("total")) is not None:
        data["cpu"] = {"cpu_use_percent": cpu_total}

    # --- hardware sensors
    sensors: dict[str, Any] = {}
    for sensor in _items(payload, "sensors"):
        label = sensor.get("label")
        sensor_type = sensor.get("type")
        if not label or not sensor_type:
            continue
        sensors[label] = {sensor_type: sensor.get("value")}
    if sensors:
        data["sensors"] = sensors

    # --- containers
    # v5 replaced the v4 docker plugin with "containers" (flat field names).
    # Aggregates cover active containers only (core parity); the per-container
    # dict includes every container so a status sensor can report stopped
    # containers too.  Fields may be missing entirely when stats are
    # disabled server-side ("disable_stats") — those stay None.
    containers = _items(payload, "containers")
    if containers:
        active = [container for container in containers if _is_active(container)]
        data["docker"] = {
            "docker_active": len(active),
            "docker_cpu_use": round(
                sum((container.get("cpu_percent") or 0) for container in active), 1
            ),
            "docker_memory_use": _mib(
                sum((container.get("memory_usage") or 0) for container in active)
            ),
        }
        per_container: dict[str, Any] = {}
        for container in containers:
            name = container.get("name")
            if not name:
                continue
            cpu = container.get("cpu_percent")
            per_container[name] = {
                "container_cpu_use": round(cpu, 1) if cpu is not None else None,
                "container_memory_use": _mib(container.get("memory_usage")),
                "container_status": container.get("status") or container.get("Status"),
            }
        data["containers"] = per_container

    # --- gpu
    # Labels follow glances-api ("<name> (GPU <id>)"; v5 gpu_id may be a
    # string like "intel0").  Missing values stay None (→ entity
    # unavailable) instead of glances-api's 0 defaults, so e.g. an Intel
    # GPU without a temperature sensor does not report 0 °C.
    gpu: dict[str, Any] = {}
    for sensor in _items(payload, "gpu"):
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

    # --- network
    # v5 rates (bytes_recv/bytes_sent) are already bytes/second.  Link
    # capacity: v4 "speed" is bits/s, v5 "bytes_speed_rate_per_sec" is
    # bytes/s; both normalize to decimal Gbit/s (see parser_v4).
    network: dict[str, Any] = {}
    for interface in _items(payload, "network"):
        interface_name = interface.get("interface_name")
        if not interface_name:
            continue
        speed = interface.get("bytes_speed_rate_per_sec")
        network[interface_name] = {
            "is_up": interface.get("is_up"),
            "rx": interface.get("bytes_recv"),
            "tx": interface.get("bytes_sent"),
            "speed": round(speed * 8 / 10**9, 1) if speed is not None else None,
        }
    if network:
        data["network"] = network

    # --- uptime
    if (seconds := _scalar(payload, "uptime").get("seconds")) is not None:
        data["uptime"] = {"seconds": seconds}

    # NOTE: the v5 "raid" plugin was removed upstream; there is nothing to
    # normalize here (parser_v4 handles raid for v4 servers).

    return data
