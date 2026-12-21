"""Tests for the vendored Glances API client (httpx MockTransport)."""

import base64

import httpx
import pytest

from custom_components.glances_v5.api import (
    GlancesApiAuthorizationError,
    GlancesApiConnectionError,
    GlancesApiNoDataAvailable,
    GlancesApiVersionMismatch,
    GlancesClient,
)

V5_VERSION_BODY = {"version": "5.0.0", "time_since_update": 1.0}
V4_VERSION_BODY = {"version": "4.5.10", "time_since_update": 1.0}
ALL_BODY = {"mem": {"percent": 1.0}, "uptime": {"seconds": 10}}


def make_client(handler, **kwargs) -> GlancesClient:
    """Build a client whose transport is a MockTransport with ``handler``."""
    return GlancesClient(
        "glances.test",
        61208,
        httpx_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        **kwargs,
    )


def v5_handler(request: httpx.Request) -> httpx.Response:
    """A Glances 5 server: only /api/5/* routes exist."""
    path = request.url.path
    if path == "/api/5/version":
        return httpx.Response(200, json=V5_VERSION_BODY)
    if path == "/api/5/all":
        return httpx.Response(200, json=ALL_BODY)
    return httpx.Response(404)


def v4_handler(request: httpx.Request) -> httpx.Response:
    """A Glances 4 server: only /api/4/* routes exist."""
    path = request.url.path
    if path == "/api/4/version":
        return httpx.Response(200, json=V4_VERSION_BODY)
    if path == "/api/4/all":
        return httpx.Response(200, json=ALL_BODY)
    return httpx.Response(404)


async def test_detect_v5() -> None:
    """A Glances 5 server is detected on the first probe."""
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return v5_handler(request)

    async with make_client(handler) as client:
        assert await client.detect_version() == 5
        assert client.glances_version == "5.0.0"
    # Detection must not probe further once v5 answered.
    assert len(requests) == 1
    assert requests[0].url.path == "/api/5/version"


async def test_detect_v4() -> None:
    """A Glances 4 server 404s the v5 probe and answers the v4 probe."""
    async with make_client(v4_handler) as client:
        assert await client.detect_version() == 4
        assert client.glances_version == "4.5.10"


async def test_detect_v4_via_status_fallback() -> None:
    """Last-resort probe: unauthenticated /api/4/status health endpoint."""

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/4/status":
            return httpx.Response(200, json={"version": "4.3.0"})
        return httpx.Response(404)

    async with make_client(handler) as client:
        assert await client.detect_version() == 4
        assert client.glances_version == "4.3.0"


async def test_detect_unsupported_server() -> None:
    """A server without any known Glances route -> version mismatch."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404)

    async with make_client(handler) as client:
        with pytest.raises(GlancesApiVersionMismatch):
            await client.detect_version()


async def test_detect_unauthorized() -> None:
    """A password-protected server with bad credentials -> auth error."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401)

    async with make_client(handler) as client:
        with pytest.raises(GlancesApiAuthorizationError):
            await client.detect_version()


async def test_detect_connection_error() -> None:
    """Transport failures are wrapped, not leaked."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    async with make_client(handler) as client:
        with pytest.raises(GlancesApiConnectionError):
            await client.detect_version()


async def test_get_all_auto_detects() -> None:
    """get_all() detects the version on first use."""
    async with make_client(v5_handler) as client:
        assert await client.get_all() == ALL_BODY
        assert client.api_version == 5


async def test_get_all_unauthorized() -> None:
    """A 401 on /all surfaces as an auth error (drives reauth flows)."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/version"):
            return httpx.Response(200, json=V5_VERSION_BODY)
        return httpx.Response(401)

    async with make_client(handler) as client:
        with pytest.raises(GlancesApiAuthorizationError):
            await client.get_all()


async def test_get_all_unexpected_status() -> None:
    """Non-200/non-401 answers surface as no-data errors."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/version"):
            return httpx.Response(200, json=V5_VERSION_BODY)
        return httpx.Response(500)

    async with make_client(handler) as client:
        with pytest.raises(GlancesApiNoDataAvailable):
            await client.get_all()


@pytest.mark.parametrize("body", [b"[1, 2, 3]", b"not json"])
async def test_get_all_bad_payload(body: bytes) -> None:
    """Invalid JSON and non-object JSON bodies surface as no-data errors."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/version"):
            return httpx.Response(200, json=V5_VERSION_BODY)
        return httpx.Response(200, content=body)

    async with make_client(handler) as client:
        with pytest.raises(GlancesApiNoDataAvailable):
            await client.get_all()


async def test_basic_auth_header() -> None:
    """Credentials are sent as HTTP basic auth; username defaults to "glances"."""
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return v5_handler(request)

    async with make_client(handler, password="s3cret") as client:
        await client.detect_version()

    expected = base64.b64encode(b"glances:s3cret").decode()
    assert captured[0].headers["Authorization"] == f"Basic {expected}"


async def test_basic_auth_explicit_username() -> None:
    """An explicit username overrides the default."""
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return v5_handler(request)

    async with make_client(handler, username="admin", password="pw") as client:
        await client.detect_version()

    expected = base64.b64encode(b"admin:pw").decode()
    assert captured[0].headers["Authorization"] == f"Basic {expected}"


async def test_close_keeps_injected_client() -> None:
    """close() must not close an injected client; the client stays usable."""
    client = make_client(v5_handler)
    await client.detect_version()
    await client.close()
    # Still functional after close (injected client is owned by the caller).
    assert await client.get_all() == ALL_BODY


async def test_host_whitespace_trimmed() -> None:
    """Stray whitespace around the host is trimmed (URL-safety guard)."""
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return v5_handler(request)

    async with GlancesClient(
        "  glances.test  ",
        61208,
        httpx_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    ) as client:
        assert client.host == "glances.test"
        assert client.description == "glances.test:61208"
        assert await client.detect_version() == 5
        # The request URL uses the trimmed host (no whitespace in the
        # authority, which would otherwise fail DNS resolution).
        assert requests[-1].url.host == "glances.test"
        assert requests[-1].url.port == 61208
