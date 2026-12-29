"""Tests for the config flow."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from custom_components.sp530e.const import DOMAIN

from .conftest import ENTITY, RELAY

INPUT = {"name": "Shower strip", "host": "127.0.0.1", "relay": RELAY}
COMPONENT = Path(__file__).resolve().parent.parent / "custom_components" / DOMAIN


async def start(hass, data):
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    return await hass.config_entries.flow.async_configure(flow["flow_id"], data)


async def test_relay_open_skips_check(hass, controller) -> None:
    hass.states.async_set(RELAY, "off")
    result = await start(hass, INPUT)
    assert result["type"] == "create_entry"
    assert result["title"] == "Shower strip"
    assert result["data"] == {"host": "127.0.0.1", "relay": RELAY}
    assert controller.connections == 0
    await hass.async_block_till_done()
    assert (await start(hass, INPUT))["reason"] == "already_configured"


async def test_relay_closed_checks_controller(hass, controller) -> None:
    hass.states.async_set(RELAY, "on")
    result = await start(hass, INPUT)
    assert result["errors"] == {"base": "cannot_connect"}
    controller.powered = True
    controller.body[1] = 0x81
    result = await hass.config_entries.flow.async_configure(result["flow_id"], INPUT)
    assert result["errors"] == {"base": "unsupported_light_type"}
    controller.body[1] = 0x8E
    result = await hass.config_entries.flow.async_configure(result["flow_id"], INPUT)
    assert result["type"] == "create_entry"
    await hass.async_block_till_done(wait_background_tasks=True)


@pytest.mark.parametrize(
    "host", ["8.8.8.8", "example.com", "", "0.0.0.0", "224.0.0.1", "10.0.0.1:80"]
)
async def test_address_must_be_local(hass, host) -> None:
    result = await start(hass, {**INPUT, "host": host})
    assert result["errors"] == {"host": "invalid_host"}


async def test_relay_cannot_be_our_own_light(hass, entry) -> None:
    result = await start(hass, {**INPUT, "host": "10.0.0.1", "relay": ENTITY})
    assert result["errors"] == {"relay": "invalid_relay"}


def test_translations_match() -> None:
    def keys(value, prefix=""):
        if not isinstance(value, dict):
            return {prefix}
        return {k for key, item in value.items() for k in keys(item, f"{prefix}.{key}")}

    strings = json.loads((COMPONENT / "strings.json").read_text())
    assert json.loads((COMPONENT / "translations" / "en.json").read_text()) == strings
    italian = json.loads((COMPONENT / "translations" / "it.json").read_text())
    assert keys(italian) == keys(strings)
