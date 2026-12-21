"""Config flow for the Glances v5 integration."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_SSL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
)
from homeassistant.helpers import config_validation as cv

from .api import (
    GlancesApiAuthorizationError,
    GlancesApiError,
    GlancesApiVersionMismatch,
    GlancesClient,
)
from .const import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    DEFAULT_SSL,
    DEFAULT_TIMEOUT,
    DEFAULT_USERNAME,
    DEFAULT_VERIFY_SSL,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)


def _strip_host(user_input: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of ``user_input`` with the host trimmed.

    A stray leading/trailing space (easy to introduce by pasting into
    the form) would otherwise surface as a confusing "cannot connect"
    error, because the whitespace ends up in the URL authority.  The
    trimming happens here rather than in the schema: HA serializes the
    form's schema to serve it to the frontend, and bare callables in
    ``vol.All`` break that serialization (ValueError -> "Config flow
    could not be loaded: 500").
    """
    return {**user_input, CONF_HOST: user_input[CONF_HOST].strip()}


DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST, default=DEFAULT_HOST): cv.string,
        vol.Optional(CONF_USERNAME): cv.string,
        vol.Optional(CONF_PASSWORD): cv.string,
        vol.Required(CONF_PORT, default=DEFAULT_PORT): cv.port,
        vol.Optional(CONF_SSL, default=DEFAULT_SSL): cv.boolean,
        vol.Optional(CONF_VERIFY_SSL, default=DEFAULT_VERIFY_SSL): cv.boolean,
    }
)


class GlancesV5ConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the Glances v5 config flow."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step."""
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input = _strip_host(user_input)
            if not user_input[CONF_HOST]:
                errors = {"base": "invalid_host"}
            else:
                await self.async_set_unique_id(
                    f"{user_input[CONF_HOST]}:{user_input[CONF_PORT]}"
                )
                self._abort_if_unique_id_configured()
                self._async_abort_entries_match(
                    {
                        CONF_HOST: user_input[CONF_HOST],
                        CONF_PORT: user_input[CONF_PORT],
                    }
                )
                errors, glances_version = await self._async_validate_input(user_input)
                if not errors:
                    return self.async_create_entry(
                        title=self._entry_title(user_input[CONF_HOST], glances_version),
                        data=user_input,
                    )

        return self.async_show_form(
            step_id="user", data_schema=DATA_SCHEMA, errors=errors
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Perform reauth upon an API authentication error."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm the reauth dialog."""
        errors: dict[str, str] = {}
        reauth_entry = self._get_reauth_entry()
        if user_input is not None:
            merged = {**reauth_entry.data, **user_input}
            errors, _ = await self._async_validate_input(merged)
            if not errors:
                self.hass.config_entries.async_update_entry(reauth_entry, data=merged)
                await self.hass.config_entries.async_reload(reauth_entry.entry_id)
                return self.async_abort(reason="reauth_successful")

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): cv.string}),
            errors=errors,
            description_placeholders={
                "username": reauth_entry.data.get(CONF_USERNAME, DEFAULT_USERNAME)
            },
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle reconfiguration of the connection settings."""
        errors: dict[str, str] = {}
        entry = self._get_reconfigure_entry()
        if user_input is not None:
            user_input = _strip_host(user_input)
            # An empty password field keeps the stored password.
            if not user_input.get(CONF_PASSWORD):
                user_input.pop(CONF_PASSWORD, None)
            if not user_input[CONF_HOST]:
                errors = {"base": "invalid_host"}
            else:
                self._async_abort_entries_match(
                    {
                        CONF_HOST: user_input[CONF_HOST],
                        CONF_PORT: user_input[CONF_PORT],
                    }
                )
                errors, glances_version = await self._async_validate_input(
                    {**entry.data, **user_input}
                )
                if not errors:
                    return self.async_update_reload_and_abort(
                        entry,
                        data_updates=user_input,
                        title=self._entry_title(user_input[CONF_HOST], glances_version),
                        unique_id=f"{user_input[CONF_HOST]}:{user_input[CONF_PORT]}",
                    )

        suggested_values = {
            key: value
            for key, value in (user_input or entry.data).items()
            if key != CONF_PASSWORD
        }
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                DATA_SCHEMA, suggested_values
            ),
            errors=errors,
        )

    async def _async_validate_input(
        self, user_input: dict[str, Any]
    ) -> tuple[dict[str, str], str | None]:
        """Validate the connection settings against the live server.

        Returns a tuple of (errors, detected Glances version string or
        None); an empty errors dict means the settings are usable.
        """
        client = GlancesClient(
            user_input[CONF_HOST],
            user_input[CONF_PORT],
            ssl=user_input.get(CONF_SSL, DEFAULT_SSL),
            verify_ssl=user_input.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL),
            username=user_input.get(CONF_USERNAME),
            password=user_input.get(CONF_PASSWORD),
            timeout=DEFAULT_TIMEOUT,
        )
        glances_version: str | None = None
        try:
            await client.detect_version()
            glances_version = client.glances_version
            errors: dict[str, str] = {}
        except GlancesApiAuthorizationError:
            errors = {"base": "invalid_auth"}
        except GlancesApiVersionMismatch:
            errors = {"base": "unsupported_version"}
        except GlancesApiError:
            errors = {"base": "cannot_connect"}
        finally:
            await client.close()
        return errors, glances_version

    @staticmethod
    def _entry_title(host: str, glances_version: str | None) -> str:
        """Build the config entry title, including the version when known."""
        if glances_version:
            return f"Glances {glances_version} @ {host}"
        return f"Glances @ {host}"
