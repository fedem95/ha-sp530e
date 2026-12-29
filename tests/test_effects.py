"""Tests for the effect table."""

import json
from pathlib import Path

import pytest
from custom_components.sp530e.effects import EFFECTS
from custom_components.sp530e.light import build_commands
from custom_components.sp530e.protocol import (
    CMD_BRIGHTNESS,
    CMD_MODE,
    LEVEL_COLOR,
    LEVEL_WHITE,
    ControllerState,
)

COMPONENT = Path(__file__).parent.parent / "custom_components" / "sp530e"


@pytest.mark.parametrize(
    ("key", "mode", "number"),
    [
        # First and last of every family, so that no table can shift unnoticed.
        ("rainbow", 3, 0x01),
        ("rainbow_spin", 3, 0x08),
        ("red_yellow_fire", 3, 0x09),
        ("blue_cyan_fire", 3, 0x0E),
        ("red_comet", 3, 0x0F),
        ("white_comet", 3, 0x15),
        ("red_meteor", 3, 0x16),
        ("white_meteor", 3, 0x1C),
        ("red_green_gradual_snake", 3, 0x1D),
        ("green_white_gradual_snake", 3, 0x27),
        ("purple_white_gradual_snake", 3, 0x31),
        ("red_wave", 3, 0x32),
        ("white_wave", 3, 0x38),
        ("red_green_wave", 3, 0x39),
        ("red_blue_wave", 3, 0x3A),
        ("purple_white_wave", 3, 0x4D),
        ("red_stars", 3, 0x4E),
        ("white_stars", 3, 0x54),
        ("red_background_stars", 3, 0x55),
        ("purple_background_stars", 3, 0x5A),
        ("red_background_white_stars", 3, 0x5B),
        ("white_background_white_stars", 3, 0x61),
        ("red_breath", 3, 0x62),
        ("white_breath", 3, 0x68),
        ("red_stacking", 3, 0x69),
        ("white_stacking", 3, 0x6F),
        ("full_color_stack", 3, 0x70),
        ("red_green_stack", 3, 0x71),
        ("purple_white_stack", 3, 0x76),
        ("red_blue_white_snake", 3, 0x77),
        ("green_white_snake", 3, 0x7C),
        ("red_comet_spin", 3, 0x7D),
        ("white_comet_spin", 3, 0x83),
        ("red_dot_spin", 3, 0x84),
        ("white_dot_spin", 3, 0x8A),
        ("red_segment_spin", 3, 0x8B),
        ("white_segment_spin", 3, 0x91),
        ("gradient", 3, 0x92),
        ("white_only_breath", 4, 0x01),
        ("white_only_stacking", 4, 0x0A),
    ],
)
def test_numbers(key: str, mode: int, number: int) -> None:
    """The names must stay on the numbers of the controller."""
    assert EFFECTS[key] == (mode, number)


def test_no_duplicates() -> None:
    """Every number has its own name."""
    assert len(EFFECTS) == len(set(EFFECTS.values())) == 156


@pytest.mark.parametrize(
    "file", ["strings.json", "translations/en.json", "translations/it.json"]
)
def test_translations(file: str) -> None:
    """Every effect has a name, different from the others."""
    strings = json.loads((COMPONENT / file).read_text())
    names = strings["entity"]["light"]["strip"]["state_attributes"]["effect"]["state"]
    assert set(names) == {"off", *EFFECTS}
    assert len(set(names.values())) == len(names)


@pytest.mark.parametrize(
    ("key", "channel"),
    [("rainbow", LEVEL_COLOR), ("white_only_wave", LEVEL_WHITE)],
)
def test_brightness_channel(key: str, channel: int) -> None:
    """White effects are dimmed through the white level."""
    state = ControllerState(
        light_type=0x8E,
        power=True,
        mode=1,
        effect=1,
        color_level=120,
        white_level=40,
        rgb=(255, 0, 0),
        cold=0,
        warm=255,
    )
    assert build_commands(state, {"effect": key}) == [
        (CMD_MODE, bytes(EFFECTS[key])),
        (CMD_BRIGHTNESS, bytes((channel, 120))),
    ]
