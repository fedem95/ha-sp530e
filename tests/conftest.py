"""Shared fixtures: a fake controller and the relay that powers it."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

import custom_components

# The test library may have imported its own custom_components: add this one.
custom_components.__path__ = [
    str(Path(__file__).resolve().parent.parent / "custom_components"),
    *custom_components.__path__,
]

from custom_components.sp530e import const, light, protocol  # noqa: E402

RELAY = "light.relay"
ENTITY = "light.shower_strip"

# First bytes of the state chunk read from a real controller.
REAL_BODY = bytes.fromhex("018e0001001a033a01ffffffffff807f0a3c01") + bytes(92)


class FakeController:
    """Speak the protocol on localhost. It answers only while it has power."""

    def __init__(self) -> None:
        self.body = bytearray(REAL_BODY)
        self.commands: list[tuple[int, bytes]] = []
        self.connections = 0
        self.powered = False
        self.ignore: set[int] = set()
        self.server: asyncio.Server | None = None
        self.port = 0
        self.boot: asyncio.TimerHandle | None = None

    async def start(self) -> None:
        self.server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        self.server.close()

    def apply(self, cmd: int, data: bytes) -> None:
        if cmd in self.ignore:
            return
        if cmd == 0x50:
            self.body[3] = data[0]
        elif cmd == 0x51:
            self.body[9 + data[0]] = data[1]
        elif cmd == 0x52:
            self.body[11:14] = data[:3]
            self.body[9] = data[3]
        elif cmd == 0x53:
            self.body[6:8] = data
        elif cmd == 0x61:
            self.body[14:16] = data

    async def _serve(self, reader, writer) -> None:
        self.connections += 1
        try:
            while self.powered:
                head = await reader.readexactly(13)
                data = await reader.readexactly(int.from_bytes(head[11:13], "big"))
                if head[7] == 2:
                    size = len(self.body).to_bytes(2, "big")
                    payload = b"\x01\x01\x00\x02\xaa\xbb\x03" + size + bytes(self.body)
                else:
                    self.commands.append((head[7], data))
                    self.apply(head[7], data)
                    payload = b""  # an acknowledgement, to be skipped
                writer.write(
                    head[:8] + b"\0\0\0" + len(payload).to_bytes(2, "big") + payload
                )
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Load the integration from this repository."""
    return


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    """Shorten the waits."""
    monkeypatch.setattr(protocol, "SETTLE_DELAY", 0)
    monkeypatch.setattr(protocol, "TIMEOUT", 0.5)
    monkeypatch.setattr(light, "BOOT_RETRY_DELAY", 0.02)
    monkeypatch.setattr(light, "BOOT_TIMEOUT", 0.5)
    monkeypatch.setattr(light, "RELAY_TIMEOUT", 0.3)


@pytest.fixture
async def controller(socket_enabled, monkeypatch):
    """Run the fake controller."""
    fake = FakeController()
    await fake.start()
    monkeypatch.setattr(protocol.SP530EClient.__init__, "__defaults__", (fake.port,))
    yield fake
    await fake.stop()


@pytest.fixture
def relay(hass, controller):
    """Register a relay that gives power to the fake controller."""
    calls: list[str] = []

    async def handle(call) -> None:
        if call.data["entity_id"] != [RELAY] and call.data["entity_id"] != RELAY:
            return
        calls.append(call.service)
        set_relay(hass, controller, call.service == "turn_on")

    hass.states.async_set(RELAY, "off")
    return calls, handle


def set_relay(hass, controller, on: bool, boot_delay: float = 0.05) -> None:
    """Operate the relay, as from the wall switch."""
    if controller.boot:
        controller.boot.cancel()
    if on:
        controller.boot = hass.loop.call_later(
            boot_delay, setattr, controller, "powered", True
        )
    else:
        controller.powered = False
    hass.states.async_set(RELAY, "on" if on else "off")


@pytest.fixture
async def entry(hass, relay):
    """Set up the integration with the relay open."""
    calls, handle = relay
    config_entry = MockConfigEntry(
        domain=const.DOMAIN,
        title="Shower strip",
        data={"host": "127.0.0.1", "relay": RELAY},
    )
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    # The light domain now has its real services: wrap them for the fake relay.
    for service in ("turn_on", "turn_off"):
        original = hass.services.async_services_internal()["light"][service]

        def wrap(original=original):
            async def dispatch(call) -> None:
                if call.data["entity_id"] in (RELAY, [RELAY]):
                    await handle(call)
                else:
                    await original.job.target(call)

            return dispatch

        hass.services.async_register("light", service, wrap(), original.schema)
    return config_entry
