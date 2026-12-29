"""Config flow for the SP530E integration."""

from __future__ import annotations

from ipaddress import ip_address
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_NAME, STATE_ON
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import selector

from .const import CONF_RELAY, DOMAIN
from .protocol import SP530EClient, SP530EError, UnsupportedLightType

SCHEMA = vol.Schema(
    {
        vol.Required(CONF_NAME): selector.TextSelector(),
        vol.Required(CONF_HOST): selector.TextSelector(),
        vol.Required(CONF_RELAY): selector.EntitySelector(
            selector.EntitySelectorConfig(domain=["light", "switch"])
        ),
    }
)


def local_address(value: str) -> str | None:
    """Return the normalized address, or None unless it is a private one.

    The protocol has no authentication and no encryption: it must never leave
    the local network.
    """
    try:
        address = ip_address(value.strip())
    except ValueError:
        return None
    if not address.is_private or address.is_unspecified or address.is_multicast:
        return None
    return str(address)


class SP530EConfigFlow(ConfigFlow, domain=DOMAIN):
    """Ask for the controller address and for the relay that powers it."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the only step."""
        errors: dict[str, str] = {}
        if user_input is not None:
            host = local_address(user_input[CONF_HOST])
            relay = user_input[CONF_RELAY]
            entity = er.async_get(self.hass).async_get(relay)
            if host is None:
                errors[CONF_HOST] = "invalid_host"
            elif entity is not None and entity.platform == DOMAIN:
                # The light would operate itself, forever.
                errors[CONF_RELAY] = "invalid_relay"
            else:
                self._async_abort_entries_match({CONF_HOST: host})
                if error := await self._async_check(host, relay):
                    errors["base"] = error
                else:
                    return self.async_create_entry(
                        title=user_input[CONF_NAME],
                        data={CONF_HOST: host, CONF_RELAY: relay},
                    )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(SCHEMA, user_input),
            errors=errors,
        )

    async def _async_check(self, host: str, relay: str) -> str | None:
        """Read the state once. With the relay open there is nothing to check."""
        state = self.hass.states.get(relay)
        if state is None or state.state != STATE_ON:
            return None
        try:
            await SP530EClient(host).async_get_state()
        except UnsupportedLightType:
            return "unsupported_light_type"
        except SP530EError:
            return "cannot_connect"
        return None
