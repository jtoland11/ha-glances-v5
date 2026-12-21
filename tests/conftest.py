"""Pytest configuration for the Glances v5 integration tests.

Puts the repository root on ``sys.path`` so tests — and Home Assistant's
own custom-component loader (which does ``import custom_components`` and
scans its ``__path__``) — resolve the integration as
``custom_components.glances_v5``: one import path shared by tests and HA.
"""

import sys
from pathlib import Path
from typing import Any

import pytest

from custom_components.glances_v5.const import DOMAIN

REPO_ROOT = Path(__file__).parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from custom_components.glances_v5.api import (  # noqa: E402
    GlancesApiAuthorizationError,
    GlancesApiConnectionError,
    GlancesApiVersionMismatch,
)


class StubGlancesClient:
    """In-memory stand-in for ``GlancesClient`` in flow/platform tests."""

    #: detect_version() behavior: "v5", "v4", "auth", "conn", "unsupported"
    behavior: str = "v5"
    #: payload returned by get_all()
    payload: dict[str, Any] = {}
    #: constructor kwargs of the most recent instantiation
    init_kwargs: dict[str, Any] = {}

    def __init__(self, host: str, port: int = 61208, **kwargs: Any) -> None:
        type(self).init_kwargs = {"host": host, "port": port, **kwargs}
        self.host = host
        self.port = port
        self.api_version: int | None = None
        self.glances_version: str | None = None

    async def detect_version(self) -> int:
        if self.behavior == "auth":
            raise GlancesApiAuthorizationError("unauthorized")
        if self.behavior == "conn":
            raise GlancesApiConnectionError("connection refused")
        if self.behavior == "unsupported":
            raise GlancesApiVersionMismatch("no supported API")
        self.api_version = 5 if self.behavior == "v5" else 4
        self.glances_version = "5.0.0" if self.behavior == "v5" else "4.5.10"
        return self.api_version

    async def get_all(self) -> dict[str, Any]:
        if self.api_version is None:
            await self.detect_version()
        return self.payload

    async def close(self) -> None:
        """No-op."""


@pytest.fixture(name="stub_client")
def fixture_stub_client(monkeypatch: pytest.MonkeyPatch) -> type[StubGlancesClient]:
    """Replace GlancesClient in the integration with the stub."""
    StubGlancesClient.behavior = "v5"
    StubGlancesClient.payload = {}
    StubGlancesClient.init_kwargs = {}
    monkeypatch.setattr("custom_components.glances_v5.GlancesClient", StubGlancesClient)
    monkeypatch.setattr(
        "custom_components.glances_v5.config_flow.GlancesClient", StubGlancesClient
    )
    return StubGlancesClient


@pytest.fixture(name="get_entry_device")
def fixture_get_entry_device():
    """Return a helper that looks up an entry's device across HA versions.

    HA >= 2026.10 scopes device identifiers per config entry and deprecated
    ``async_get_device(identifiers=...)`` in favor of
    ``async_get_device_by_identifier(identifier, config_entry_id)``.
    """

    def _get(device_registry, entry):
        identifier = (DOMAIN, entry.entry_id)
        if hasattr(device_registry, "async_get_device_by_identifier"):
            return device_registry.async_get_device_by_identifier(
                identifier, entry.entry_id
            )
        return device_registry.async_get_device(identifiers={identifier})

    return _get
