"""Light entity: a relay and an SP530E controller seen as a single light."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_COLOR_TEMP_KELVIN,
    ATTR_EFFECT,
    ATTR_RGB_COLOR,
    EFFECT_OFF,
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
from homeassistant.const import (
    ATTR_ENTITY_ID,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event

from . import SP530EConfigEntry
from .const import (
    BOOT_RETRY_DELAY,
    BOOT_TIMEOUT,
    CONF_RELAY,
    DOMAIN,
    MAX_KELVIN,
    MIN_KELVIN,
    RELAY_TIMEOUT,
)
from .const import SCAN_INTERVAL as SCAN_INTERVAL
from .protocol import (
    CMD_BRIGHTNESS,
    CMD_MODE,
    CMD_POWER,
    CMD_STATIC_CCT,
    CMD_STATIC_RGB,
    LEVEL_COLOR,
    LEVEL_WHITE,
    MODE_DYNAMIC_COLOR,
    MODE_STATIC_COLOR,
    MODE_STATIC_WHITE,
    STATIC_EFFECT,
    Command,
    ControllerState,
    SP530EClient,
    SP530EError,
    UnsupportedLightType,
)

_LOGGER = logging.getLogger(__name__)

PARALLEL_UPDATES = 0

# Effect key -> (mode, effect number). Only effects seen on a real strip.
EFFECTS = {"red_blue_wave": (MODE_DYNAMIC_COLOR, 0x3A)}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SP530EConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the light."""
    async_add_entities([SP530ELight(entry)])


def kelvin_to_mix(kelvin: int) -> tuple[int, int]:
    """Convert a color temperature to the cold and warm levels."""
    kelvin = min(max(kelvin, MIN_KELVIN), MAX_KELVIN)
    cold = round(255 * (kelvin - MIN_KELVIN) / (MAX_KELVIN - MIN_KELVIN))
    return cold, 255 - cold


def mix_to_kelvin(cold: int, warm: int) -> int:
    """Convert the cold and warm levels to a color temperature."""
    if not cold + warm:
        return MIN_KELVIN
    return round(MIN_KELVIN + (MAX_KELVIN - MIN_KELVIN) * cold / (cold + warm))


def build_commands(state: ControllerState, kwargs: dict[str, Any]) -> list[Command]:
    """Translate the arguments of light.turn_on, given the current state."""
    commands: list[Command] = []
    level = max(1, kwargs.get(ATTR_BRIGHTNESS, state.level))
    effect = kwargs.get(ATTR_EFFECT)

    if not state.power:
        commands.append((CMD_POWER, b"\x01"))

    def set_mode(mode: int, number: int) -> None:
        if (state.mode, state.effect) != (mode, number):
            commands.append((CMD_MODE, bytes((mode, number))))

    if ATTR_COLOR_TEMP_KELVIN in kwargs:
        set_mode(MODE_STATIC_WHITE, STATIC_EFFECT)
        mix = kelvin_to_mix(kwargs[ATTR_COLOR_TEMP_KELVIN])
        commands.append((CMD_STATIC_CCT, bytes(mix)))
        commands.append((CMD_BRIGHTNESS, bytes((LEVEL_WHITE, level))))
    elif ATTR_RGB_COLOR in kwargs or effect == EFFECT_OFF:
        # Without a color, leaving an effect goes back to the last solid color.
        rgb = kwargs.get(ATTR_RGB_COLOR, state.rgb)
        if ATTR_RGB_COLOR in kwargs or state.mode not in (
            MODE_STATIC_COLOR,
            MODE_STATIC_WHITE,
        ):
            set_mode(MODE_STATIC_COLOR, STATIC_EFFECT)
            commands.append((CMD_STATIC_RGB, bytes((*rgb, level))))
        elif ATTR_BRIGHTNESS in kwargs:
            channel = LEVEL_WHITE if state.is_white else LEVEL_COLOR
            commands.append((CMD_BRIGHTNESS, bytes((channel, level))))
    elif effect in EFFECTS:
        set_mode(*EFFECTS[effect])
        commands.append((CMD_BRIGHTNESS, bytes((LEVEL_COLOR, level))))
    elif ATTR_BRIGHTNESS in kwargs:
        channel = LEVEL_WHITE if state.is_white else LEVEL_COLOR
        commands.append((CMD_BRIGHTNESS, bytes((channel, level))))
    return commands


def commands_applied(state: ControllerState, commands: list[Command]) -> bool:
    """Tell whether the controller reports what the commands asked for."""
    for cmd, data in commands:
        values = tuple(data)
        if cmd == CMD_POWER:
            applied = state.power == bool(values[0])
        elif cmd == CMD_MODE:
            applied = (state.mode, state.effect) == values
        elif cmd == CMD_STATIC_RGB:
            applied = (*state.rgb, state.color_level) == values
        elif cmd == CMD_STATIC_CCT:
            applied = (state.cold, state.warm) == values
        else:
            level = state.white_level if values[0] == LEVEL_WHITE else state.color_level
            applied = level == values[1]
        if not applied:
            return False
    return True


class SP530ELight(LightEntity):
    """The relay decides on and off, the controller decides how it looks."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_translation_key = "strip"
    _attr_supported_color_modes = {ColorMode.RGB, ColorMode.COLOR_TEMP}
    _attr_supported_features = LightEntityFeature.EFFECT
    _attr_effect_list = [EFFECT_OFF, *EFFECTS]
    _attr_min_color_temp_kelvin = MIN_KELVIN
    _attr_max_color_temp_kelvin = MAX_KELVIN

    def __init__(self, entry: SP530EConfigEntry) -> None:
        """Initialize the light."""
        self._entry = entry
        self._client: SP530EClient = entry.runtime_data
        self._relay: str = entry.data[CONF_RELAY]
        self._state: ControllerState | None = None
        # Changes whenever the relay opens: whoever is waiting must give up.
        self._power_cycle = 0
        self._attr_unique_id = entry.entry_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            manufacturer="BTF-Lighting",
            model="SP530E",
            name=entry.title,
        )

    async def async_added_to_hass(self) -> None:
        """Follow the relay, whoever operates it."""
        self.async_on_remove(
            async_track_state_change_event(
                self.hass, self._relay, self._async_relay_changed
            )
        )
        if self._relay_state == STATE_ON:
            self._async_refresh_in_background()

    @property
    def _relay_state(self) -> str:
        state = self.hass.states.get(self._relay)
        return STATE_UNAVAILABLE if state is None else state.state

    @callback
    def _async_relay_changed(self, event: Event[EventStateChangedData]) -> None:
        old, new = event.data["old_state"], event.data["new_state"]
        if new is not None and new.state == STATE_OFF:
            self._power_cycle += 1
        elif (
            new is not None
            and new.state == STATE_ON
            and (old is None or old.state != STATE_ON)
        ):
            self._async_refresh_in_background()
        self.async_write_ha_state()

    @callback
    def _async_refresh_in_background(self) -> None:
        self._entry.async_create_background_task(
            self.hass, self._async_refresh_after_boot(), f"{DOMAIN} refresh"
        )

    async def _async_refresh_after_boot(self) -> None:
        """Read the state as soon as the controller is back on the network."""
        try:
            await self._async_wait_for_controller(self._power_cycle)
        except SP530EError as err:
            _LOGGER.warning("Relay closed but the controller is missing: %s", err)
        self.async_write_ha_state()

    async def _async_wait_for_controller(self, cycle: int) -> bool:
        """Wait for the controller to boot. Return False if the relay opened."""
        deadline = self.hass.loop.time() + BOOT_TIMEOUT
        while cycle == self._power_cycle:
            try:
                state = await self._client.async_get_state()
            except UnsupportedLightType:
                raise
            except SP530EError:
                if self.hass.loop.time() >= deadline:
                    raise
                await asyncio.sleep(BOOT_RETRY_DELAY)
                continue
            if cycle == self._power_cycle:
                self._state = state
                return True
        return False

    @property
    def available(self) -> bool:
        """The relay is enough: with it open the controller is just off."""
        return self._relay_state not in (STATE_UNAVAILABLE, STATE_UNKNOWN)

    @property
    def is_on(self) -> bool:
        """Return True if the relay is closed and the strip was not turned off."""
        if self._relay_state != STATE_ON:
            return False
        return self._state is None or self._state.power

    @property
    def brightness(self) -> int | None:
        """Return the brightness."""
        return None if self._state is None else self._state.level

    @property
    def color_mode(self) -> ColorMode:
        """Return the color mode."""
        if self._state is None:
            return ColorMode.UNKNOWN
        if self._state.mode == MODE_STATIC_COLOR:
            return ColorMode.RGB
        if self._state.mode == MODE_STATIC_WHITE:
            return ColorMode.COLOR_TEMP
        # An effect has no single color.
        return ColorMode.BRIGHTNESS if self.effect else ColorMode.UNKNOWN

    @property
    def rgb_color(self) -> tuple[int, int, int] | None:
        """Return the solid color."""
        return None if self._state is None else self._state.rgb

    @property
    def color_temp_kelvin(self) -> int | None:
        """Return the color temperature."""
        if self._state is None:
            return None
        return mix_to_kelvin(self._state.cold, self._state.warm)

    @property
    def effect(self) -> str | None:
        """Return the effect, or None if it is one this integration cannot set."""
        if self._state is None:
            return None
        if self._state.mode in (MODE_STATIC_COLOR, MODE_STATIC_WHITE):
            return EFFECT_OFF
        current = (self._state.mode, self._state.effect)
        return next((key for key, value in EFFECTS.items() if value == current), None)

    async def async_update(self) -> None:
        """Pick up changes made with the vendor app."""
        if self._relay_state != STATE_ON:
            return
        cycle = self._power_cycle
        try:
            state = await self._client.async_get_state()
        except SP530EError as err:
            _LOGGER.debug("State not read: %s", err)
            return
        if cycle == self._power_cycle:
            self._state = state

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Close the relay, wait for the controller, then set the look."""
        cycle = self._power_cycle
        if self._relay_state != STATE_ON:
            await self._async_call_relay(SERVICE_TURN_ON)
            if not await self._async_wait_for_relay(cycle):
                return
        try:
            if not await self._async_wait_for_controller(cycle) or self._state is None:
                return
            commands = build_commands(self._state, kwargs)
            for _ in range(2):
                if not commands or cycle != self._power_cycle:
                    return
                state = await self._client.async_send(commands)
                if cycle != self._power_cycle:
                    return
                self._state = state
                if commands_applied(state, commands):
                    return
        except UnsupportedLightType as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="unsupported_light_type"
            ) from err
        except SP530EError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="no_answer"
            ) from err
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="not_applied"
        )

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Open the relay: the controller loses power too."""
        self._power_cycle += 1
        await self._async_call_relay(SERVICE_TURN_OFF)

    async def _async_call_relay(self, service: str) -> None:
        await self.hass.services.async_call(
            self._relay.partition(".")[0],
            service,
            {ATTR_ENTITY_ID: self._relay},
            blocking=True,
            context=self._context,
        )

    async def _async_wait_for_relay(self, cycle: int) -> bool:
        """Wait for the relay to close. Return False if told to open again."""
        deadline = self.hass.loop.time() + RELAY_TIMEOUT
        while cycle == self._power_cycle:
            if self._relay_state == STATE_ON:
                return True
            if self.hass.loop.time() >= deadline:
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="relay_not_on"
                )
            await asyncio.sleep(0.1)
        return False
