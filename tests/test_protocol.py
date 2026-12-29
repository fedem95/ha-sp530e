"""Tests against a hostile or broken peer."""

from __future__ import annotations

import asyncio
import random

import pytest

from custom_components.sp530e import protocol

HEADER = protocol.MAGIC + bytes((protocol.CMD_STATUS, 0, 0, 0))


@pytest.mark.parametrize(
    "reply",
    [
        b"HTTP/1.1 200 OK\r\n\r\n",
        HEADER + b"\xff\xff",
        HEADER + b"\x00\x10" + b"short",
        HEADER + b"\x00\x00",
        b"",
    ],
)
async def test_bad_replies(socket_enabled, monkeypatch, reply) -> None:
    monkeypatch.setattr(protocol, "TIMEOUT", 0.3)

    async def serve(reader, writer) -> None:
        await reader.readexactly(protocol.HEADER_LEN)
        writer.write(reply)
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    with pytest.raises(protocol.SP530EError):
        await protocol.SP530EClient("127.0.0.1", port).async_get_state()
    server.close()


async def test_endless_unrelated_replies(socket_enabled, monkeypatch) -> None:
    """A peer that never sends the status cannot keep the client busy."""
    monkeypatch.setattr(protocol, "TIMEOUT", 0.3)

    async def serve(reader, writer) -> None:
        try:
            while True:
                writer.write(protocol.encode(protocol.CMD_POWER))
                await writer.drain()
                await asyncio.sleep(0.001)
        except ConnectionError:
            pass

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with asyncio.timeout(2):
        with pytest.raises(protocol.SP530EError):
            await protocol.SP530EClient("127.0.0.1", port).async_get_state()
    server.close()
    await asyncio.sleep(0.05)


def test_random_payloads_never_crash() -> None:
    rng = random.Random(1)
    for _ in range(20000):
        payload = bytearray(rng.randbytes(rng.randrange(80)))
        if payload:
            payload[0] = rng.randrange(3)
        try:
            protocol.parse_state(bytes(payload))
        except protocol.SP530EError:
            pass
