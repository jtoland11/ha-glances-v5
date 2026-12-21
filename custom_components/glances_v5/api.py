"""Vendored async client for the Glances REST API (v4 and v5).

Why this is vendored
--------------------
The ``glances-api`` PyPI package used by Home Assistant's core ``glances``
integration only speaks API v3/v4 and its ``get_ha_sensor_data()`` assumes
the pre-v5 payload shapes.  Glances 5 is a breaking rewrite:

* the API root moved from ``/api/4`` to ``/api/5``, and unknown routes and
  fields return 404 instead of being ignored;
* collection plugins (``fs``, ``diskio``, ``sensors``, ``gpu``, ``network``,
  ``containers``, ...) now return ``{"_key": ..., "_levels": ..., "data":
  [...]}`` envelopes instead of bare lists;
* several fields were renamed (``cpu.total`` -> ``cpu_percent``, network and
  diskio rates are pre-divided, etc.).

This module ships the small httpx client the integration needs instead:
connection handling (basic auth, TLS verification, timeouts), API version
detection and ``GET /api/<v>/all``.  Payload normalization lives in the
``parser_v4``/``parser_v5`` modules.

The module deliberately does **not** import Home Assistant, so it can be
exercised with plain pytest (e.g. against ``httpx.MockTransport``) or a
live server (see ``scripts/live_check.py``).
"""

from __future__ import annotations

import logging
from typing import Any, Final

import httpx

from .const import API_V4, API_V5, DEFAULT_PORT, DEFAULT_TIMEOUT, DEFAULT_USERNAME

_LOGGER = logging.getLogger(__name__)

# Version probe endpoints, in order; the first one answering HTTP 200 wins.
#
# * Glances 5 exposes a dedicated ``/api/5/version`` route and answers 404
#   for anything outside its ``/api/5`` tree.
# * Glances 4 resolves ``/api/4/version`` through its generic
#   ``/api/4/<plugin>`` route (``version`` is a built-in plugin) and answers
#   404 for anything outside ``/api/4``.  ``/api/4/status`` is an
#   unauthenticated health endpoint present on every Glances 4 release and
#   is kept as a last-resort probe.
_VERSION_PROBES: Final[tuple[tuple[int, str], ...]] = (
    (API_V5, f"/api/{API_V5}/version"),
    (API_V4, f"/api/{API_V4}/version"),
    (API_V4, f"/api/{API_V4}/status"),
)


class GlancesApiError(Exception):
    """Base error for the Glances API client."""


class GlancesApiConnectionError(GlancesApiError):
    """The Glances server could not be reached."""


class GlancesApiAuthorizationError(GlancesApiError):
    """The Glances server rejected the credentials (HTTP 401)."""


class GlancesApiNoDataAvailable(GlancesApiError):
    """The server answered with an unexpected status code or payload."""


class GlancesApiVersionMismatch(GlancesApiError):
    """No supported Glances REST API (v4 or v5) is available on the server."""


def _version_from_response(response: httpx.Response) -> str | None:
    """Best-effort extraction of the server version string from a probe body."""
    try:
        data = response.json()
    except ValueError:
        return None
    if isinstance(data, dict) and isinstance(version := data.get("version"), str):
        return version
    return None


class GlancesClient:
    """Minimal async client for Glances v4/v5 servers.

    The client is intentionally tiny: it connects, detects the API version
    and returns the raw ``/api/<v>/all`` payload.  Turning that payload into
    sensor data is the job of ``parser_v4``/``parser_v5``.

    An external ``httpx.AsyncClient`` can be injected (the caller keeps
    ownership of its lifecycle); otherwise the client creates and owns its
    own, configured with ``verify_ssl`` and ``timeout``.
    """

    def __init__(
        self,
        host: str,
        port: int = DEFAULT_PORT,
        *,
        ssl: bool = False,
        verify_ssl: bool = True,
        username: str | None = None,
        password: str | None = None,
        timeout: int = DEFAULT_TIMEOUT,
        httpx_client: httpx.AsyncClient | None = None,
    ) -> None:
        """Initialize the client."""
        # Defensive: trim stray whitespace around the host (a config
        # entry saved before the flow-level validation existed could
        # contain e.g. " 192.0.2.5", which breaks URL resolution).
        self.host = host.strip()
        self.port = port
        self.ssl = ssl
        self.verify_ssl = verify_ssl
        self.username = username
        self.password = password
        self.timeout = timeout

        scheme = "https" if ssl else "http"
        self._base_url = f"{scheme}://{self.host}:{self.port}"

        self._injected_client = httpx_client
        self._client: httpx.AsyncClient | None = httpx_client

        #: Major API version (4 or 5), set by :meth:`detect_version`.
        self.api_version: int | None = None
        #: Server version string (e.g. ``"5.0.0"``), when the server reports one.
        self.glances_version: str | None = None

    @property
    def description(self) -> str:
        """Human-readable server address, for logs and errors."""
        return f"{self.host}:{self.port}"

    @property
    def api_url(self) -> str:
        """API root URL for the detected version (raises if not detected yet)."""
        if self.api_version is None:
            raise GlancesApiVersionMismatch("API version has not been detected yet")
        return f"{self._base_url}/api/{self.api_version}"

    async def detect_version(self) -> int:
        """Detect the Glances REST API version exposed by the server.

        Probes the endpoints in ``_VERSION_PROBES`` in order and stores the
        result on the client (``api_version`` plus a best-effort
        ``glances_version`` string).

        Raises:
            GlancesApiConnectionError: the server could not be reached.
            GlancesApiAuthorizationError: no probe succeeded and at least
                one answered HTTP 401.
            GlancesApiVersionMismatch: no probe recognized a v4/v5 API.
        """
        saw_unauthorized = False
        for version, path in _VERSION_PROBES:
            response = await self._request("GET", path)
            if response.status_code == httpx.codes.OK:
                self.api_version = version
                self.glances_version = _version_from_response(response)
                _LOGGER.debug(
                    "Detected Glances API v%d (%s) at %s",
                    version,
                    self.glances_version or "unknown version",
                    self.description,
                )
                return version
            if response.status_code == httpx.codes.UNAUTHORIZED:
                # The server is password-protected (or rejected our
                # credentials).  Remember that and keep probing, so a v4
                # server that answers 401 to the v5 probe is not
                # misreported as "unsupported version".
                saw_unauthorized = True

        if saw_unauthorized:
            raise GlancesApiAuthorizationError(
                f"Unauthorized accessing the Glances API at {self.description}"
            )
        raise GlancesApiVersionMismatch(
            f"No supported Glances API (v4 or v5) found at {self.description}"
        )

    async def get_all(self) -> dict[str, Any]:
        """Return the full ``/api/<version>/all`` payload as a dict.

        The API version is detected on first use if not already known.

        Raises:
            GlancesApiConnectionError: the server could not be reached.
            GlancesApiAuthorizationError: the server answered HTTP 401.
            GlancesApiNoDataAvailable: unexpected status code or payload.
            GlancesApiVersionMismatch: as for :meth:`detect_version`.
        """
        if self.api_version is None:
            await self.detect_version()
        assert self.api_version is not None  # detect_version() guarantees this
        return await self._get_json(f"/api/{self.api_version}/all")

    async def close(self) -> None:
        """Close the HTTP client, but only if this instance created it."""
        if self._client is not None and self._client is not self._injected_client:
            await self._client.aclose()
        self._client = self._injected_client

    async def __aenter__(self) -> GlancesClient:
        """Enter an async context manager."""
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        """Exit an async context manager, closing owned resources."""
        await self.close()

    def _get_client(self) -> httpx.AsyncClient:
        """Return the httpx client, creating it on first use."""
        if self._client is None:
            self._client = httpx.AsyncClient(
                verify=self.verify_ssl,
                timeout=httpx.Timeout(float(self.timeout)),
            )
        return self._client

    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        """Send a request, wrapping transport errors in client exceptions."""
        url = f"{self._base_url}{path}"
        if self.password is not None:
            # Glances basic auth: any usable username with the configured
            # password; default to the documented "glances" username.
            kwargs.setdefault(
                "auth", (self.username or DEFAULT_USERNAME, self.password)
            )
        try:
            return await self._get_client().request(method, url, **kwargs)
        except httpx.HTTPError as err:
            raise GlancesApiConnectionError(
                f"Error connecting to Glances at {self.description}: {err!r}"
            ) from err

    async def _get_json(self, path: str) -> Any:
        """GET ``path`` and return the decoded JSON body (dict-checked)."""
        response = await self._request("GET", path)
        if response.status_code == httpx.codes.UNAUTHORIZED:
            raise GlancesApiAuthorizationError(
                f"Unauthorized accessing {path} on {self.description}"
            )
        if response.status_code != httpx.codes.OK:
            raise GlancesApiNoDataAvailable(
                f"Unexpected HTTP {response.status_code} from {path} "
                f"on {self.description}"
            )
        try:
            data = response.json()
        except ValueError as err:
            raise GlancesApiNoDataAvailable(
                f"Could not decode JSON from {path} on {self.description}"
            ) from err
        if not isinstance(data, dict):
            raise GlancesApiNoDataAvailable(
                f"Expected a JSON object from {path} on {self.description}, "
                f"got {type(data).__name__}"
            )
        return data
