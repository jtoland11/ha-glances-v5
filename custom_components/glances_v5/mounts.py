"""Classify filesystem mount points reported by the Glances ``fs`` plugin.

Glances servers frequently run inside containers (the standard
``nicolargo/glances`` deployment), where the container runtime
bind-mounts individual *files* into the container — NVIDIA driver
libraries and binaries, ``/etc/hostname``, ``os-release``, the Glances
config file, and so on.  The ``fs`` plugin lists every mount point
verbatim, so those files show up as "filesystems": dozens of duplicate
sensor entities, all reporting the same underlying host-disk stats.

:func:`is_filesystem_mount` separates real filesystem mounts from
bind-mounted files with two conservative signals:

1. mount points below a *system file directory* (``/usr``, ``/etc``,
   ``/bin``, ``/sbin``, ``/lib*``) are never real mounts: on bare-metal
   servers nothing is mounted there, and inside containers those trees
   only ever hold injected files.  ``/boot`` is deliberately excluded —
   it is a real partition on many systems;
2. a mount point whose final path segment carries a dot
   (``libcuda.so.615.71.10``, ``nvidia_icd.json``, ``glances.conf``)
   is a bind-mounted file; real mount points are directories.

Trade-off: a real mount point whose final segment contains a dot
(e.g. ``/mnt/data.v1``) is treated as a file and skipped.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

#: First path components that only ever contain injected files, never
#: real filesystem mounts.
_SYSTEM_FILE_DIRS = frozenset(
    {
        "bin",
        "sbin",
        "usr",
        "etc",
        "lib",
        "lib32",
        "lib64",
        "libx32",
    }
)

#: Synthetic mount-point label for the host-filesystem fallback (see
#: :func:`resolve_filesystems`).  Numbered on collision ("/host-2", …).
HOST_MOUNT_LABEL = "/host"


def is_filesystem_mount(mnt_point: str) -> bool:
    """Return True when ``mnt_point`` looks like a real filesystem mount.

    Bind-mounted files (container noise) return False; real directory
    mounts — including ``/``, ZFS datasets and network mounts — return
    True.
    """
    if not mnt_point or not isinstance(mnt_point, str):
        return False
    # Strip trailing slashes; "/" normalizes back to the root mount.
    path = mnt_point.rstrip("/") or "/"
    parts = path.split("/")
    # Anything below /usr, /etc, /bin, /sbin or /lib* is injected-file
    # territory (parts[0] is "" for absolute paths).
    if len(parts) > 2 and parts[1] in _SYSTEM_FILE_DIRS:
        return False
    # Real mount points are directories; a dotted final segment means a
    # file (extension).
    return "." not in parts[-1]


def _underlying_key(entry: dict[str, Any]) -> Any:
    """Stable identity of the filesystem a bind-mounted file comes from.

    ``device_name`` is the right key when present (it is on every
    Glances v4/v5 deployment seen so far); otherwise fall back to the
    stat figures, which are identical for entries of the same filesystem
    within one snapshot.
    """
    device = entry.get("device_name")
    if isinstance(device, str) and device:
        return device
    return (entry.get("size"), entry.get("used"))


def resolve_filesystems(entries: Iterable[Any]) -> dict[str, dict[str, Any]]:
    """Choose which raw ``fs`` plugin entries to expose as sensors.

    Returns a mapping of exposed label → raw entry:

    * **Real directory mounts** pass through under their own mount
      point; bind-mounted files are dropped (the v0.1.3 behaviour).
    * **Host-filesystem fallback**: when a server reports *no* real
      mounts at all — the containerized-Glances case where only
      injected files (NVIDIA driver files, ``/etc/hostname``, …) are
      visible — the underlying host filesystem is still measurable
      through those entries (they all stat the same filesystem).  In
      that case one entry per *unique* underlying filesystem is exposed
      under a synthetic ``/host`` label (numbered ``/host-2``, … on
      collision), giving a small, stable disk-sensor set instead of
      dozens of duplicate file "filesystems" — or none at all.

    File entries are processed in sorted order (device, mount point) so
    label assignment is deterministic across polls even with several
    distinct underlying filesystems.
    """
    items = [e for e in entries if isinstance(e, dict) and e.get("mnt_point")]
    real = [e for e in items if is_filesystem_mount(e["mnt_point"])]
    if real:
        return {e["mnt_point"]: e for e in real}

    files = sorted(
        items,
        key=lambda e: (str(e.get("device_name") or ""), str(e["mnt_point"])),
    )
    selected: dict[str, dict[str, Any]] = {}
    seen: set[Any] = set()
    for entry in files:
        key = _underlying_key(entry)
        if key in seen:
            continue
        seen.add(key)
        label = (
            HOST_MOUNT_LABEL if len(seen) == 1 else f"{HOST_MOUNT_LABEL}-{len(seen)}"
        )
        selected[label] = entry
    return selected
