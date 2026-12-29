"""Tests for the light."""

from __future__ import annotations

import asyncio

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.sp530e import light, protocol

from .conftest import ENTITY, RELAY, set_relay


async def turn_on(hass, **data) -> None:
    await hass.services.async_call(
        "light", "turn_on", {"entity_id": ENTITY, **data}, blocking=True
    )


async def turn_off(hass) -> None:
    await hass.services.async_call(
        "light", "turn_off", {"entity_id": ENTITY}, blocking=True
    )


async def settle(hass) -> None:
    await asyncio.sleep(0.2)
    await hass.async_block_till_done(wait_background_tasks=True)


def get_light(hass) -> light.SP530ELight:
    return hass.data["entity_components"]["light"].get_entity(ENTITY)


async def poll(hass) -> None:
    await get_light(hass).async_update_ha_state(True)


async def test_off_at_startup(hass, entry, controller) -> None:
    state = hass.states.get(ENTITY)
    assert state.state == "off"
    assert controller.connections == 0


async def test_turn_on_uses_relay_and_keeps_look(
    hass, entry, relay, controller
) -> None:
    await turn_on(hass)
    await settle(hass)
    assert relay[0] == ["turn_on"]
    assert controller.commands == []
    state = hass.states.get(ENTITY)
    assert state.state == "on"
    assert state.attributes["effect"] == "red_blue_wave"
    assert state.attributes["brightness"] == 255
    assert state.attributes["color_mode"] == "brightness"


async def test_color_from_off(hass, entry, relay, controller) -> None:
    await turn_on(hass, rgb_color=[0, 255, 0], brightness=100)
    assert relay[0] == ["turn_on"]
    assert controller.commands == [
        (0x53, bytes((1, 1))),
        (0x52, bytes((0, 255, 0, 100))),
    ]
    state = hass.states.get(ENTITY)
    assert state.attributes["rgb_color"] == (0, 255, 0)
    assert state.attributes["brightness"] == 100
    assert state.attributes["effect"] == "off"


async def test_white_then_brightness(hass, entry, controller) -> None:
    await turn_on(hass, color_temp_kelvin=2700)
    assert controller.commands == [
        (0x53, bytes((2, 1))),
        (0x61, bytes((0, 255))),
        (0x51, bytes((1, 255))),
    ]
    controller.commands.clear()
    await turn_on(hass, brightness=50)
    assert controller.commands == [(0x51, bytes((1, 50)))]
    state = hass.states.get(ENTITY)
    assert state.attributes["color_temp_kelvin"] == 2700
    assert state.attributes["brightness"] == 50


async def test_effect_and_back_to_color(hass, entry, controller) -> None:
    await turn_on(hass, rgb_color=[10, 20, 30])
    await turn_on(hass, effect="red_blue_wave")
    assert hass.states.get(ENTITY).attributes["effect"] == "red_blue_wave"
    await turn_on(hass, effect="off")
    state = hass.states.get(ENTITY)
    assert state.attributes["effect"] == "off"
    assert state.attributes["rgb_color"] == (10, 20, 30)


async def test_turn_off_opens_relay_only(hass, entry, relay, controller) -> None:
    await turn_on(hass)
    await turn_off(hass)
    assert relay[0] == ["turn_on", "turn_off"]
    assert controller.commands == []
    assert hass.states.get(ENTITY).state == "off"


async def test_wall_switch(hass, entry, relay, controller) -> None:
    set_relay(hass, controller, True)
    await settle(hass)
    state = hass.states.get(ENTITY)
    assert state.state == "on"
    assert state.attributes["effect"] == "red_blue_wave"
    set_relay(hass, controller, False)
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY).state == "off"
    assert relay[0] == []


async def test_turned_off_while_booting(hass, entry, relay, controller) -> None:
    """Switching off during the wait must not turn into an error or a command."""
    controller.powered = False
    task = hass.async_create_task(turn_on(hass, rgb_color=[1, 2, 3]))
    await asyncio.sleep(0.01)
    await turn_off(hass)
    controller.powered = False
    await task
    assert controller.commands == []
    assert hass.states.get(ENTITY).state == "off"


async def test_relay_without_feedback(hass, entry, controller, monkeypatch) -> None:
    """The relay never reports that it is closed."""

    async def no_feedback(service) -> None:
        return

    entity = get_light(hass)
    monkeypatch.setattr(entity, "_async_call_relay", no_feedback)
    task = hass.async_create_task(entity.async_turn_on(rgb_color=(1, 2, 3)))
    await asyncio.sleep(0.05)
    await entity.async_turn_off()
    await task  # the user gave up: no error
    assert controller.commands == []

    with pytest.raises(HomeAssistantError) as err:
        await entity.async_turn_on()
    assert err.value.translation_key == "relay_not_on"


async def test_late_controller_is_picked_up(hass, entry, controller) -> None:
    set_relay(hass, controller, True, boot_delay=1.0)
    await asyncio.sleep(0.8)
    assert hass.states.get(ENTITY).attributes["brightness"] is None
    await asyncio.sleep(0.4)
    await poll(hass)
    assert hass.states.get(ENTITY).attributes["brightness"] == 255


async def test_controller_missing(hass, entry, relay, controller, monkeypatch) -> None:
    await controller.stop()
    with pytest.raises(HomeAssistantError) as err:
        await turn_on(hass, brightness=10)
    assert err.value.translation_key == "no_answer"
    assert hass.states.get(ENTITY).state == "on"


async def test_command_ignored_is_reported(hass, entry, controller) -> None:
    controller.ignore = {0x51}
    with pytest.raises(HomeAssistantError) as err:
        await turn_on(hass, brightness=10)
    assert err.value.translation_key == "not_applied"
    assert controller.commands == [(0x51, bytes((0, 10)))] * 2


async def test_turned_off_from_app(hass, entry, controller) -> None:
    await turn_on(hass)
    controller.body[3] = 0
    await poll(hass)
    assert hass.states.get(ENTITY).state == "off"
    await turn_on(hass)
    assert controller.commands == [(0x50, b"\x01")]
    assert hass.states.get(ENTITY).state == "on"


async def test_relay_unavailable(hass, entry) -> None:
    hass.states.async_set(RELAY, "unavailable")
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY).state == "unavailable"


async def test_unload(hass, entry) -> None:
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_configuration_commands_refused(controller) -> None:
    client = protocol.SP530EClient("127.0.0.1")
    for cmd in (0x08, 0x0A, 0x0B, 0x6A, 0x6B):
        with pytest.raises(ValueError):
            await client.async_send([(cmd, b"\x01")])
    assert controller.connections == 0


async def test_unsupported_strip(controller) -> None:
    controller.powered = True
    controller.body[1] = 0x81
    with pytest.raises(protocol.UnsupportedLightType):
        await protocol.SP530EClient("127.0.0.1").async_get_state()


@pytest.mark.parametrize(
    "payload", [b"", b"\x01", b"\x01\x03\x00\x6f\x01\x8e", bytes(40)]
)
def test_bad_payload(payload) -> None:
    with pytest.raises(protocol.SP530EError):
        protocol.parse_state(payload)


def test_kelvin_round_trip() -> None:
    assert light.kelvin_to_mix(2700) == (0, 255)
    assert light.kelvin_to_mix(6500) == (255, 0)
    for kelvin in range(2700, 6501, 100):
        assert abs(light.mix_to_kelvin(*light.kelvin_to_mix(kelvin)) - kelvin) <= 8
