"""BLE transport for one SKLight lantern: handshake + 7-byte commands."""

from __future__ import annotations

import asyncio
import datetime
import logging

from bleak.backends.device import BLEDevice
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection

from .const import (
    CHAR_AUTH,
    CHAR_CMD,
    CHAR_NOTIFY,
    CHAR_TIME,
    CHAR_TIMER,
    CMD_POWER,
    CMD_RGB,
    CMD_SCENE,
    CMD_WHITE,
    MFG_NAME,
    MFG_PASSWORD,
    WHITE_FLOOR,
)

_LOGGER = logging.getLogger(__name__)


def packet(cmd: int, *payload: int) -> bytes:
    p = bytearray([0xFA, cmd, 0, 0, 0, 0, 0])
    for i, b in enumerate(payload):
        p[2 + i] = b & 0xFF
    return bytes(p)


def auth_response(mac: str, challenge: bytes) -> bytes:
    m = bytes.fromhex(mac.replace(":", "").replace("-", ""))
    if len(m) != 6 or len(challenge) < 4:
        raise ValueError(f"bad mac/challenge: {mac} {challenge.hex()}")
    a = bytearray([0xFF] * 14)
    a[0] = m[0] ^ m[1] ^ m[2] ^ challenge[0] ^ challenge[1]
    a[1] = m[3] ^ m[4] ^ m[5] ^ challenge[2] ^ challenge[3]
    return bytes(a)


def time_bytes() -> bytes:
    now = datetime.datetime.now()
    return bytes([now.weekday(), now.hour, now.minute, now.second])


def decode_adv(manufacturer_data: dict[int, bytes]) -> dict:
    info: dict = {}
    d = manufacturer_data.get(MFG_PASSWORD)
    if d and len(d) == 12:
        info["password"] = bytes(d[8 + i] ^ d[2 + i] for i in range(4)).decode("ascii", "replace")
        info["type"] = d[6]
    n = manufacturer_data.get(MFG_NAME)
    if n:
        info["name"] = bytes(n).decode("ascii", "replace").strip("\x00")
    return info


class SKLightState:
    """Last known lantern state, parsed from the fff2 report."""

    def __init__(self) -> None:
        self.is_on: bool | None = None
        self.mode: str | None = None  # rgb | white | scene
        self.rgb: tuple[int, int, int] | None = None
        self.white: int | None = None
        self.scene: int | None = None

    def apply(self, data: bytes) -> None:
        if not data:
            return
        k = data[0]
        if k == CMD_RGB and len(data) >= 4:
            self.mode, self.rgb, self.is_on = "rgb", (data[1], data[2], data[3]), True
        elif k == CMD_WHITE and len(data) >= 2:
            self.mode, self.white, self.is_on = "white", data[1], True
        elif k == CMD_POWER and len(data) >= 2:
            self.is_on = data[1] == 1
        elif k == CMD_SCENE and len(data) >= 2:
            self.mode, self.scene, self.is_on = "scene", data[1], True


class SKLightDevice:
    def __init__(self, address: str, name: str) -> None:
        self.address = address
        self.name = name
        self.ble_device: BLEDevice | None = None
        self.state = SKLightState()
        self._lock = asyncio.Lock()

    async def _write(self, client, char, data: bytes) -> None:
        props = client.services.get_characteristic(char).properties
        await client.write_gatt_char(char, data, response=("write" in props))

    async def send(self, *packets: bytes) -> None:
        """Connect, authenticate, send packets, capture the state report, disconnect."""
        if self.ble_device is None:
            raise RuntimeError(f"{self.name}: no BLE device in range")
        async with self._lock:
            reports: list[bytes] = []
            # lanterns sit at the edge of the garage proxy's range (-97..-101 dBm);
            # sessions drop mid-write and the proxy slot takes a moment to free up
            client = await establish_connection(BleakClientWithServiceCache, self.ble_device, self.name, max_attempts=6)
            try:
                await client.start_notify(CHAR_NOTIFY, lambda _h, d: reports.append(bytes(d)))
                challenge = await client.read_gatt_char(CHAR_AUTH)
                resp = auth_response(self.address, bytes(challenge))
                for _ in range(3):
                    await self._write(client, CHAR_AUTH, resp)
                await self._write(client, CHAR_TIME, time_bytes())
                try:
                    await client.read_gatt_char(CHAR_TIMER)
                except Exception as e:  # noqa: BLE001 - optional read
                    _LOGGER.debug("%s optional timer read failed: %s", self.name, e)
                for p in packets:
                    _LOGGER.debug("%s <- %s", self.name, p.hex())
                    await self._write(client, CHAR_CMD, p)
                    await asyncio.sleep(0.4)
                await asyncio.sleep(0.5)
            finally:
                await client.disconnect()
            for r in reports:
                self.state.apply(r)

    # convenience wrappers used by the light entity
    async def set_rgb(self, r: int, g: int, b: int) -> None:
        await self.send(packet(CMD_RGB, r, g, b))
        self.state.mode, self.state.rgb, self.state.is_on = "rgb", (r, g, b), True

    async def set_white(self, level: int) -> None:
        level = max(WHITE_FLOOR, min(255, level))
        await self.send(packet(CMD_WHITE, level))
        self.state.mode, self.state.white, self.state.is_on = "white", level, True

    async def set_scene(self, n: int) -> None:
        await self.send(packet(CMD_SCENE, n))
        self.state.mode, self.state.scene, self.state.is_on = "scene", n, True

    async def set_power(self, on: bool) -> None:
        await self.send(packet(CMD_POWER, 1 if on else 0))
        self.state.is_on = on
