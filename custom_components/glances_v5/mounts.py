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
