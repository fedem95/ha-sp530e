"""SP530E LED controller powered through a relay."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, Platform
from homeassistant.core import HomeAssistant

from .protocol import SP530EClient

PLATFORMS = [Platform.LIGHT]

type SP530EConfigEntry = ConfigEntry[SP530EClient]


async def async_setup_entry(hass: HomeAssistant, entry: SP530EConfigEntry) -> bool:
    """Set up the controller. It may well be without power: that is not an error."""
    entry.runtime_data = SP530EClient(entry.data[CONF_HOST])
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SP530EConfigEntry) -> bool:
    """Unload the controller."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
