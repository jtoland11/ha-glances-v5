"""Tests for the mount-point classifier (bind-mounted file noise filter)."""

import pytest

from custom_components.glances_v5.mounts import is_filesystem_mount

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
