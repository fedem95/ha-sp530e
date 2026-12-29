"""Local TCP protocol of the BanlanX SP530E.

The packet layout and the command numbers were documented by the UniLED project
(https://github.com/monty68/uniled) and checked on a real controller.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass

PORT = 8587
TIMEOUT = 5.0
SETTLE_DELAY = 0.4

MAGIC = b"SPTECH\x00"
HEADER_LEN = 13
# A real status reply is about 430 bytes long.
MAX_PAYLOAD_LEN = 4096

CMD_STATUS = 0x02
CMD_POWER = 0x50
CMD_BRIGHTNESS = 0x51
CMD_STATIC_RGB = 0x52
CMD_MODE = 0x53
CMD_STATIC_CCT = 0x61

# Commands that write the strip configuration (0x08, 0x0A, 0x0B, 0x6A, 0x6B)
# are left out on purpose: a wrong value there survives a power cycle.
ALLOWED_COMMANDS = frozenset(
    {CMD_POWER, CMD_BRIGHTNESS, CMD_STATIC_RGB, CMD_MODE, CMD_STATIC_CCT}
)

LEVEL_COLOR = 0
LEVEL_WHITE = 1

MODE_STATIC_COLOR = 1
MODE_STATIC_WHITE = 2
MODE_DYNAMIC_COLOR = 3
MODE_DYNAMIC_WHITE = 4
# Static, dynamic and sound modes for white channels: they use the white level.
WHITE_MODES = frozenset({2, 4, 6})
STATIC_EFFECT = 1

LIGHT_TYPE_SPI_RGBCCT_2 = 0x8E
SUPPORTED_LIGHT_TYPES = frozenset({LIGHT_TYPE_SPI_RGBCCT_2})

CHUNK_STATE = 3
CHUNK_STATE_MIN_LEN = 16

type Command = tuple[int, bytes]


class SP530EError(Exception):
    """The controller did not answer, or answered something unexpected."""


class UnsupportedLightType(SP530EError):
    """The controller drives a kind of strip this integration was not tested on."""


@dataclass(frozen=True, slots=True)
class ControllerState:
    """State reported by the controller."""

    light_type: int
    power: bool
    mode: int
    effect: int
    color_level: int
    white_level: int
    rgb: tuple[int, int, int]
    cold: int
    warm: int

    @property
    def is_white(self) -> bool:
        """Return True if the white level drives the brightness."""
        return self.mode in WHITE_MODES

    @property
    def level(self) -> int:
        """Return the brightness level in use."""
        return self.white_level if self.is_white else self.color_level


def encode(cmd: int, data: bytes = b"") -> bytes:
    """Build a packet."""
    return MAGIC + bytes((cmd, 0, 0, 0)) + len(data).to_bytes(2, "big") + data


def parse_state(payload: bytes) -> ControllerState:
    """Extract the state from the payload of a status reply."""
    if not payload:
        raise SP530EError("Empty status reply")
    size_len = payload[0] + 1
    pos = 1
    while pos + 1 + size_len <= len(payload):
        kind = payload[pos]
        start = pos + 1 + size_len
        end = start + int.from_bytes(payload[pos + 1 : start], "big")
        if kind == CHUNK_STATE:
            body = payload[start:end]
            if end > len(payload) or len(body) < CHUNK_STATE_MIN_LEN:
                break
            return ControllerState(
                light_type=body[1],
                power=bool(body[3]),
                mode=body[6],
                effect=body[7],
                color_level=body[9],
                white_level=body[10],
                rgb=(body[11], body[12], body[13]),
                cold=body[14],
                warm=body[15],
            )
        pos = end
    raise SP530EError("Incomplete status reply")


class SP530EClient:
    """Talk to the controller, one short connection at a time.

    The controller serves one client at a time, so the connection is closed
    after every exchange to leave room for the vendor app.
    """

    def __init__(self, host: str, port: int = PORT) -> None:
        """Store the address."""
        self._host = host
        self._port = port
        self._lock = asyncio.Lock()

    async def async_get_state(self) -> ControllerState:
        """Read the state."""
        return await self.async_send(())

    async def async_send(self, commands: Sequence[Command]) -> ControllerState:
        """Send the commands, then read the resulting state."""
        for cmd, _ in commands:
            if cmd not in ALLOWED_COMMANDS:
                raise ValueError(f"Command 0x{cmd:02x} is not allowed")
        async with self._lock:
            try:
                async with asyncio.timeout(TIMEOUT):
                    reader, writer = await asyncio.open_connection(
                        self._host, self._port
                    )
                try:
                    for cmd, data in commands:
                        writer.write(encode(cmd, data))
                        async with asyncio.timeout(TIMEOUT):
                            await writer.drain()
                        await asyncio.sleep(SETTLE_DELAY)
                    async with asyncio.timeout(TIMEOUT):
                        writer.write(encode(CMD_STATUS))
                        await writer.drain()
                        state = parse_state(await self._read_status(reader))
                finally:
                    writer.close()
            except (OSError, TimeoutError, asyncio.IncompleteReadError) as err:
                raise SP530EError(f"No answer from the controller: {err!r}") from err
        if state.light_type not in SUPPORTED_LIGHT_TYPES:
            raise UnsupportedLightType(f"Light type 0x{state.light_type:02x}")
        return state

    @staticmethod
    async def _read_status(reader: asyncio.StreamReader) -> bytes:
        """Return the payload of the next status reply, skipping other replies."""
        while True:
            header = await reader.readexactly(HEADER_LEN)
            if not header.startswith(MAGIC):
                raise SP530EError("Unexpected reply header")
            size = int.from_bytes(header[11:13], "big")
            if size > MAX_PAYLOAD_LEN:
                raise SP530EError("Reply too long")
            payload = await reader.readexactly(size)
            if header[7] == CMD_STATUS:
                return payload
