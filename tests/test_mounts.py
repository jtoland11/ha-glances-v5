"""Tests for the mount-point classifier (bind-mounted file noise filter)."""

import pytest

from custom_components.glances_v5.mounts import (
    HOST_MOUNT_LABEL,
    is_filesystem_mount,
    resolve_filesystems,
)

# Real filesystem mounts that must be kept, including the shapes seen on
# the homelab servers (ext4, ZFS datasets, tmpfs, network mounts).
REAL_MOUNTS = [
    "/",
    "/boot",
    "/home",
    "/var",
    "/var/lib/docker",
    "/mnt/data",
    "/mnt/data/",  # trailing slash
    "/media/frigate",
    "/srv",
    "/opt/app",
    "/tank/bigbertha/dataset",  # ZFS dataset
    "/dev/shm",  # real tmpfs mount
    "/ssl",  # v4 fixture mount
    "/media",  # v4 fixture mount
]

# Bind-mounted files that must be dropped.  The NVIDIA/container-runtime
# shapes are taken from a real containerized Glances server (69 entries,
# all reporting the same host disk).
FILE_MOUNTS = [
    "/usr/bin/nvidia-smi",
    "/usr/bin/nvidia-debugdump",
    "/usr/sbin/nvidia-cuda-mps-server",
    "/usr/lib/x86_64-linux-gnu/libcuda.so.615.71.10",
    "/usr/lib/x86_64-linux-gnu/libnvidia-ml.so.615.71.10",
    "/usr/lib/firmware/nvidia/615.71.10/gsp_ga10x.bin",
    "/usr/share/nvidia/nvoptix.bin",
    "/usr/share/egl/egl_external_platform.d/10_nvidia_wayland.json",
    "/etc/OpenCL/vendors/nvidia.icd",
    "/etc/vulkan/icd.d/nvidia_icd.json",
    "/etc/hostname",
    "/etc/hosts",
    "/etc/resolv.conf",
    "/usr/lib/os-release",
    "/glances/conf/glances.conf",
    "/etc/localtime",
    # Dotted final segment outside the system trees: still a file.
    "/data/backup.tar",
    "/mnt/file.txt",
]


@pytest.mark.parametrize("mnt_point", REAL_MOUNTS)
def test_real_mounts_kept(mnt_point: str) -> None:
    assert is_filesystem_mount(mnt_point) is True


@pytest.mark.parametrize("mnt_point", FILE_MOUNTS)
def test_file_mounts_dropped(mnt_point: str) -> None:
    assert is_filesystem_mount(mnt_point) is False


def test_root_is_always_a_filesystem() -> None:
    assert is_filesystem_mount("/") is True


def test_empty_and_non_string_are_dropped() -> None:
    assert is_filesystem_mount("") is False
    assert is_filesystem_mount(None) is False  # type: ignore[arg-type]
    assert is_filesystem_mount(42) is False  # type: ignore[arg-type]


def test_dotted_directory_is_a_documented_tradeoff() -> None:
    """A real mount with a dotted final segment is skipped (by design)."""
    assert is_filesystem_mount("/mnt/data.v1") is False


# --- resolve_filesystems (exposure selection incl. the /host fallback)


def _entry(mnt_point: str, device: str | None = "/dev/sda1", **stats) -> dict:
    entry = {"mnt_point": mnt_point}
    if device is not None:
        entry["device_name"] = device
    entry.update({"size": 100, "used": 50, "free": 50, "percent": 50.0} | stats)
    return entry


def test_real_mounts_pass_through_under_own_labels() -> None:
    out = resolve_filesystems([_entry("/"), _entry("/home")])
    assert list(out) == ["/", "/home"]


def test_real_mounts_win_over_file_mounts() -> None:
    """v0.1.3 behaviour: with real mounts present, files stay dropped."""
    out = resolve_filesystems(
        [_entry("/"), _entry("/etc/hostname"), _entry("/usr/bin/x")]
    )
    assert list(out) == ["/"]


def test_file_only_server_falls_back_to_single_host() -> None:
    """All-file entries from one underlying fs -> exactly one /host."""
    entries = [
        _entry("/usr/bin/nvidia-smi", device="/dev/nvme0n1p2"),
        _entry("/etc/hostname", device="/dev/nvme0n1p2"),
        _entry("/usr/lib/os-release", device="/dev/nvme0n1p2"),
    ]
    out = resolve_filesystems(entries)
    assert list(out) == [HOST_MOUNT_LABEL]
    assert out[HOST_MOUNT_LABEL]["device_name"] == "/dev/nvme0n1p2"


def test_distinct_underlying_filesystems_are_numbered() -> None:
    entries = [
        _entry("/usr/bin/a", device="/dev/sdb1"),
        _entry("/usr/bin/b", device="/dev/sda1"),
        _entry("/usr/bin/c", device="/dev/sda1"),  # duplicate of b's filesystem
    ]
    out = resolve_filesystems(entries)
    # Sorted by (device, mnt): sda1/b first -> /host, sdb1/a second -> /host-2.
    assert list(out) == ["/host", "/host-2"]
    assert out["/host"]["mnt_point"] == "/usr/bin/b"
    assert out["/host-2"]["mnt_point"] == "/usr/bin/a"


def test_missing_device_name_dedupes_by_stats() -> None:
    entries = [
        {"mnt_point": "/x/file.bin", "size": 100, "used": 50},
        {"mnt_point": "/y/file.bin", "size": 100, "used": 50},  # same fs
        {"mnt_point": "/z/file.bin", "size": 200, "used": 50},  # other fs
    ]
    out = resolve_filesystems(entries)
    assert list(out) == ["/host", "/host-2"]


def test_junk_and_empty_entries() -> None:
    assert resolve_filesystems([]) == {}
    assert resolve_filesystems(["junk", {}, {"mnt_point": ""}, None]) == {}
