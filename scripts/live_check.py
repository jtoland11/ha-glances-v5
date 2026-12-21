#!/usr/bin/env python3
"""Validate the vendored Glances client against a live server.

Exercises version detection and ``GET /api/<v>/all`` through
``glances_v5.api.GlancesClient``, prints a summary of the payload, and
captures the raw ``/api/<v>/all`` and ``/api/<v>/pluginslist`` responses as
JSON test fixtures (default directory: ``tests/fixtures``).

Examples::

    # Against the local Glances 5 development server (no auth)
    python scripts/live_check.py --host localhost --port 61208

    # Against a password-protected server (password from the environment)
    GLANCES_PASSWORD=s3cret python scripts/live_check.py \
        --host 192.0.2.21 --username glances

Exit code is 0 on success, 1 on failure.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "custom_components"))

import httpx  # noqa: E402

from glances_v5.api import (  # noqa: E402
    GlancesApiError,
    GlancesClient,
)


def parse_args() -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="Validate the Glances client against a live server."
    )
    parser.add_argument("--host", default="localhost", help="Glances host")
    parser.add_argument("--port", type=int, default=61208, help="Glances port")
    parser.add_argument("--ssl", action="store_true", help="use HTTPS")
    parser.add_argument(
        "--verify-ssl",
        dest="verify_ssl",
        action="store_true",
        default=True,
        help="verify TLS certificates (default)",
    )
    parser.add_argument(
        "--no-verify-ssl",
        dest="verify_ssl",
        action="store_false",
        help="skip TLS certificate verification",
    )
    parser.add_argument("--username", default=None, help="basic-auth username")
    parser.add_argument(
        "--password",
        default=os.environ.get("GLANCES_PASSWORD"),
        help="basic-auth password (default: $GLANCES_PASSWORD)",
    )
    parser.add_argument(
        "--capture-dir",
        type=Path,
        default=REPO_ROOT / "tests" / "fixtures",
        help="where to write captured fixtures (default: tests/fixtures)",
    )
    parser.add_argument(
        "--no-capture",
        action="store_true",
        help="do not write fixture files",
    )
    return parser.parse_args()


def _write_json(path: Path, payload: Any) -> None:
    """Write ``payload`` to ``path`` as indented JSON."""
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


async def _fetch_pluginslist(client: GlancesClient, version: int) -> Any:
    """Fetch ``/api/<version>/pluginslist`` with plain httpx (fixture capture)."""
    scheme = "https" if client.ssl else "http"
    url = f"{scheme}://{client.host}:{client.port}/api/{version}/pluginslist"
    auth = None
    if client.password is not None:
        auth = (client.username or "glances", client.password)
    async with httpx.AsyncClient(
        verify=client.verify_ssl, timeout=float(client.timeout)
    ) as http:
        response = await http.get(url, auth=auth)
        response.raise_for_status()
        return response.json()


def _summarize(data: dict[str, Any]) -> list[str]:
    """Return spot-check lines for values the integration depends on."""
    lines: list[str] = []

    mem = data.get("mem")
    if isinstance(mem, dict):
        lines.append(f"mem: percent={mem.get('percent')} used={mem.get('used')}")
    memswap = data.get("memswap")
    if isinstance(memswap, dict):
        lines.append(
            f"memswap: percent={memswap.get('percent')} used={memswap.get('used')}"
        )
    load = data.get("load")
    if isinstance(load, dict):
        lines.append(
            f"load: min1={load.get('min1')} min5={load.get('min5')} "
            f"min15={load.get('min15')}"
        )
    uptime = data.get("uptime")
    if isinstance(uptime, dict):
        lines.append(f"uptime: seconds={uptime.get('seconds')}")
    cpu = data.get("cpu")
    if isinstance(cpu, dict):
        lines.append(f"cpu: total={cpu.get('total')}")
    quicklook = data.get("quicklook")
    if isinstance(quicklook, dict):
        lines.append(f"quicklook.cpu={quicklook.get('cpu')}")

    for key in ("fs", "diskio", "network", "sensors", "gpu", "containers"):
        value = data.get(key)
        if value is None:
            continue
        if isinstance(value, dict) and "data" in value:  # v5 envelope
            lines.append(f"{key}: {len(value['data'])} items (v5 envelope)")
        elif isinstance(value, list):
            lines.append(f"{key}: {len(value)} items")
    return lines


async def run(args: argparse.Namespace) -> int:
    """Run detection + payload fetch against the live server."""
    client = GlancesClient(
        args.host,
        args.port,
        ssl=args.ssl,
        verify_ssl=args.verify_ssl,
        username=args.username,
        password=args.password,
    )
    try:
        version = await client.detect_version()
        detail = (
            f" (server version {client.glances_version})"
            if client.glances_version
            else ""
        )
        print(f"OK: detected Glances API v{version}{detail} at {client.description}")

        data = await client.get_all()
        if not isinstance(data, dict) or not data:
            print("FAILED: /all payload is empty or not an object", file=sys.stderr)
            return 1
        keys = sorted(data)
        print(f"OK: GET /api/{version}/all returned {len(keys)} top-level keys")
        for line in _summarize(data):
            print(f"    {line}")

        if not args.no_capture:
            args.capture_dir.mkdir(parents=True, exist_ok=True)
            all_path = args.capture_dir / f"v{version}_all.json"
            _write_json(all_path, data)
            print(f"CAPTURED: {all_path} ({all_path.stat().st_size} bytes)")

            pluginslist_path = args.capture_dir / f"v{version}_pluginslist.json"
            pluginslist = await _fetch_pluginslist(client, version)
            _write_json(pluginslist_path, pluginslist)
            size = pluginslist_path.stat().st_size
            print(f"CAPTURED: {pluginslist_path} ({size} bytes)")
        return 0
    finally:
        await client.close()


def main() -> int:
    """Entry point."""
    args = parse_args()
    try:
        return asyncio.run(run(args))
    except GlancesApiError as err:
        print(f"FAILED: {err}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
