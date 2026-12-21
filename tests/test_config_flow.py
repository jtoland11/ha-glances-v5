"""Tests for the Glances v5 config flow (user/reauth/reconfigure)."""

from typing import Any

import pytest
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    SOURCE_USER,
    ConfigEntryState,
)
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_SSL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
)
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.glances_v5.const import DOMAIN

USER_INPUT: dict[str, Any] = {CONF_HOST: "glances.test"}


def _entry_data(
    host: str = "glances.test", port: int = 61208, **extra: Any
) -> dict[str, Any]:
    return {
        CONF_HOST: host,
        CONF_PORT: port,
        CONF_SSL: False,
        CONF_VERIFY_SSL: True,
        **extra,
    }


async def test_user_flow_creates_entry(
    hass, enable_custom_integrations, stub_client
) -> None:
    """The user step validates against the server and creates the entry."""
    stub_client.payload = {"mem": {"percent": 1.0}}

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Glances 5.0.0 @ glances.test"
    assert result["result"].unique_id == "glances.test:61208"
    assert result["data"] == _entry_data()

    # The freshly created entry must set up cleanly (stubbed client).
    await hass.async_block_till_done()
    entry = result["result"]
    assert entry.state is ConfigEntryState.LOADED
    # Connection settings reach the client as configured.
    assert stub_client.init_kwargs == {
        "host": "glances.test",
        "port": 61208,
        "ssl": False,
        "verify_ssl": True,
        "username": None,
        "password": None,
        "timeout": 30,
    }


async def test_user_flow_v4_title(
    hass, enable_custom_integrations, stub_client
) -> None:
    """A v4 server produces a version-appropriate entry title."""
    stub_client.behavior = "v4"
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Glances 4.5.10 @ glances.test"


@pytest.mark.parametrize(
    ("behavior", "error"),
    [
        ("auth", "invalid_auth"),
        ("conn", "cannot_connect"),
        ("unsupported", "unsupported_version"),
    ],
)
async def test_user_flow_errors(
    hass, enable_custom_integrations, stub_client, behavior: str, error: str
) -> None:
    """Validation failures map to the right config-flow errors."""
    stub_client.behavior = behavior
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}


async def test_user_flow_duplicate(
    hass, enable_custom_integrations, stub_client
) -> None:
    """An entry for the same host:port aborts with already_configured."""
    MockConfigEntry(
        domain=DOMAIN, data=_entry_data(), unique_id="glances.test:61208"
    ).add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_user_flow_strips_host_whitespace(
    hass, enable_custom_integrations, stub_client
) -> None:
    """A stray space around the host is trimmed, not stored verbatim."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "  glances.test ", CONF_PORT: 61208}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_HOST] == "glances.test"
    assert result["title"] == "Glances 5.0.0 @ glances.test"
    assert result["result"].unique_id == "glances.test:61208"
    # The client is constructed with the cleaned host, too.
    assert stub_client.init_kwargs["host"] == "glances.test"


async def test_user_flow_empty_host_rejected(
    hass, enable_custom_integrations, stub_client
) -> None:
    """A whitespace-only host re-shows the form with an error."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "   ", CONF_PORT: 61208}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {"base": "invalid_host"}


def test_flow_schema_is_frontend_serializable() -> None:
    """The form schema must survive HA's schema serialization.

    HA converts a config-flow form's ``data_schema`` to JSON before
    serving it to the frontend (voluptuous-serialize on older cores,
    probatio on newer ones).  Bare callables in the schema — e.g. a
    custom validator inside ``vol.All`` — make that raise
    ValueError, which surfaces as "Config flow could not be loaded:
    500 Internal Server Error".  This mirrors what the config-entries
    view does with every form result.
    """
    voluptuous_serialize = pytest.importorskip("voluptuous_serialize")

    from homeassistant.helpers import config_validation as cv

    from custom_components.glances_v5.config_flow import DATA_SCHEMA

    serialized = voluptuous_serialize.convert(
        DATA_SCHEMA, custom_serializer=cv.custom_serializer
    )
    assert {
        "default": "localhost",
        "name": "host",
        "required": True,
        "type": "string",
    } in serialized


async def _setup_entry(hass, **extra_data) -> MockConfigEntry:
    """Add and set up a config entry with the stubbed client."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=_entry_data(**({"host": "glances.test"} | extra_data)),
        unique_id="glances.test:61208",
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    return entry


async def test_reauth_flow_success(
    hass, enable_custom_integrations, stub_client
) -> None:
    """Reauth updates the stored password and reloads the entry."""
    entry = await _setup_entry(hass, username="glances", password="old")

    entry.async_start_reauth(hass)
    await hass.async_block_till_done()

    (flow,) = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert flow["step_id"] == "reauth_confirm"

    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {CONF_PASSWORD: "new"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_PASSWORD] == "new"
    assert entry.data[CONF_USERNAME] == "glances"  # untouched
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED


async def test_reauth_flow_invalid(
    hass, enable_custom_integrations, stub_client
) -> None:
    """A rejected password keeps the reauth form open with an error."""
    entry = await _setup_entry(hass, username="glances", password="old")

    entry.async_start_reauth(hass)
    await hass.async_block_till_done()
    (flow,) = hass.config_entries.flow.async_progress_by_handler(DOMAIN)

    stub_client.behavior = "auth"
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {CONF_PASSWORD: "wrong"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}
    assert entry.data[CONF_PASSWORD] == "old"


async def test_reconfigure_flow(hass, enable_custom_integrations, stub_client) -> None:
    """Reconfigure updates host/port, title and unique_id, then reloads."""
    entry = await _setup_entry(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_RECONFIGURE, "entry_id": entry.entry_id},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_HOST: "new.test",
            CONF_PORT: 61209,
            CONF_SSL: False,
            CONF_VERIFY_SSL: True,
        },
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_HOST] == "new.test"
    assert entry.data[CONF_PORT] == 61209
    assert entry.unique_id == "new.test:61209"
    assert entry.title == "Glances 5.0.0 @ new.test"
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED


async def test_reconfigure_flow_empty_password_keeps_stored(
    hass, enable_custom_integrations, stub_client
) -> None:
    """An empty password field during reconfigure keeps the stored one."""
    entry = await _setup_entry(hass, username="glances", password="old")

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_RECONFIGURE, "entry_id": entry.entry_id},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_HOST: "glances.test",
            CONF_PORT: 61208,
            CONF_SSL: False,
            CONF_VERIFY_SSL: True,
            CONF_PASSWORD: "",
        },
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_PASSWORD] == "old"


async def test_setup_entry_unsupported_version(
    hass, enable_custom_integrations, stub_client
) -> None:
    """A server without a supported API fails setup permanently."""
    stub_client.behavior = "unsupported"
    entry = MockConfigEntry(
        domain=DOMAIN, data=_entry_data(), unique_id="glances.test:61208"
    )
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR


async def test_setup_entry_connection_error_retries(
    hass, enable_custom_integrations, stub_client
) -> None:
    """A reachable-later server failure raises ConfigEntryNotReady (retry)."""
    stub_client.behavior = "conn"
    entry = MockConfigEntry(
        domain=DOMAIN, data=_entry_data(), unique_id="glances.test:61208"
    )
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY
