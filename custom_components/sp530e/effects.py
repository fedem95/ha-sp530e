"""Effects of the SP530E for SPI RGBCCT strips.

Numbers and names come from the UniLED project (MIT license, see the README),
which lists them for another controller of the same family. The order of the
tables matters: the position of a name is its number in the controller.
"""

from __future__ import annotations

from itertools import combinations

from .protocol import MODE_DYNAMIC_COLOR, MODE_DYNAMIC_WHITE

_COLORS = ("red", "green", "blue", "yellow", "cyan", "purple", "white")
_PAIRS = tuple("_".join(pair) for pair in combinations(_COLORS, 2))


def _family(name: str, colors: tuple[str, ...] = _COLORS) -> tuple[str, ...]:
    return tuple(f"{color}_{name}" for color in colors)


_DYNAMIC_COLOR = (
    "rainbow",  # 0x01
    *(
        f"rainbow_{name}"
        for name in ("meteor", "comet", "segment", "wave", "jump", "stars", "spin")
    ),
    *_family(  # 0x09
        "fire",
        (
            "red_yellow",
            "red_purple",
            "green_yellow",
            "green_cyan",
            "blue_purple",
            "blue_cyan",
        ),
    ),
    *_family("comet"),  # 0x0F
    *_family("meteor"),  # 0x16
    *_family("gradual_snake", _PAIRS),  # 0x1D
    *_family("wave"),  # 0x32
    *_family("wave", _PAIRS),  # 0x39
    *_family("stars"),  # 0x4E
    *_family("background_stars", _COLORS[:-1]),  # 0x55
    *_family("background_white_stars"),  # 0x5B
    *_family("breath"),  # 0x62
    *_family("stacking"),  # 0x69
    "full_color_stack",  # 0x70
    *_family(  # 0x71
        "stack",
        (
            "red_green",
            "green_blue",
            "blue_yellow",
            "yellow_cyan",
            "cyan_purple",
            "purple_white",
        ),
    ),
    *_family(  # 0x77
        "snake",
        (
            "red_blue_white",
            "green_yellow_white",
            "red_green_white",
            "red_yellow",
            "red_white",
            "green_white",
        ),
    ),
    *_family("comet_spin"),  # 0x7D
    *_family("dot_spin"),  # 0x84
    *_family("segment_spin"),  # 0x8B
    "gradient",  # 0x92
)

# These run on the white LEDs only.
_DYNAMIC_WHITE = (
    "white_only_breath",  # 0x01
    "white_only_stars",
    "white_only_meteor",
    "white_only_comet_spin",
    "white_only_dot_spin",
    "white_only_segment_spin",
    "white_only_chasing_dots",
    "white_only_comet",
    "white_only_wave",
    "white_only_stacking",  # 0x0A
)

# Effect key -> (mode, effect number).
EFFECTS: dict[str, tuple[int, int]] = {
    key: (mode, number)
    for mode, keys in (
        (MODE_DYNAMIC_COLOR, _DYNAMIC_COLOR),
        (MODE_DYNAMIC_WHITE, _DYNAMIC_WHITE),
    )
    for number, key in enumerate(keys, start=1)
}
EFFECT_KEYS = {value: key for key, value in EFFECTS.items()}
