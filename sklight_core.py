"""
sklight_core.py - protocol + connection handling for "SKLight" Bluetooth LE
lanterns (Honeywell / Sky Rich Star BT0312AA0820 and the Westinghouse and
"Smart Garden" clones that share the firmware).

Everything that talks to a lantern lives here; sklight.py (CLI), sklight_ui.py
(local web UI) and sklight_agent.py (remote bridge) are thin front ends.
See docs/protocol.md for the wire format.
"""
import asyncio
import datetime
import logging
import time

from bleak import BleakClient, BleakScanner

VERSION = "1.0.0"

log = logging.getLogger("sklight")


def uuid16(short):
    return f"0000{short}-0000-1000-8000-00805f9b34fb"


CHAR_CMD = uuid16("fff1")      # write: 7-byte command packets
CHAR_NOTIFY = uuid16("fff2")   # notify: state reports
CHAR_AUTH = uuid16("fff3")     # read challenge / write response
CHAR_TIME = uuid16("fff6")     # write clock [weekday HH mm ss]
CHAR_TIMER = uuid16("fff7")    # timer schedule (read once after handshake, like the app)
SVC_ADV = uuid16("fff4")       # service uuid carried in the advertisement
MFG_PASSWORD = 0x3111          # 12 bytes; password[i] = d[8+i] ^ d[2+i]
MFG_NAME = 0x4360              # ascii device name
ADV_NAME = "SKLight"

WHITE_FLOOR = 86               # the vendor app clamps the warm-white slider here

CMD_RGB, CMD_WHITE, CMD_POWER, CMD_SCENE = 0x01, 0x02, 0x03, 0x04

# Built-in animation names, from the vendor app's string table (p1..p9).
SCENE_NAMES = ["Glimmer", "Flash", "Dazzle", "Wink", "Vivid",
               "Spectrum", "Patriotic", "Spring", "Christmas"]


# ---------------------------------------------------------------- protocol --
def pkt(cmd, *payload):
    p = bytearray([0xFA, cmd, 0, 0, 0, 0, 0])
    for i, b in enumerate(payload):
        p[2 + i] = b & 0xFF
    return bytes(p)


def pkt_rgb(r, g, b):
    return pkt(CMD_RGB, r, g, b)


def pkt_white(level=255):
    return pkt(CMD_WHITE, max(WHITE_FLOOR, min(255, int(level))))


def pkt_power(on):
    return pkt(CMD_POWER, 1 if on else 0)


def pkt_scene(n):
    return pkt(CMD_SCENE, max(1, min(9, int(n))))


def auth_response(mac, challenge):
    """14-byte answer to the fff3 challenge; needs the lantern's real MAC."""
    m = bytes.fromhex(mac.replace(":", "").replace("-", ""))
    if len(m) != 6 or len(challenge) < 4:
        raise ValueError(f"bad mac/challenge {mac} {bytes(challenge).hex()}")
    a = bytearray([0xFF] * 14)
    a[0] = m[0] ^ m[1] ^ m[2] ^ challenge[0] ^ challenge[1]
    a[1] = m[3] ^ m[4] ^ m[5] ^ challenge[2] ^ challenge[3]
    return bytes(a)


def time_bytes(now=None):
    now = now or datetime.datetime.now()
    return bytes([now.weekday(), now.hour, now.minute, now.second])


def decode_adv(adv):
    """Pull the (obfuscated, never-sent) app password and name out of an advertisement."""
    info = {}
    d = adv.manufacturer_data.get(MFG_PASSWORD)
    if d and len(d) == 12:
        info["password"] = bytes(d[8 + i] ^ d[2 + i] for i in range(4)).decode("ascii", "replace")
        info["type"] = d[6]
    n = adv.manufacturer_data.get(MFG_NAME)
    if n:
        info["name"] = bytes(n).decode("ascii", "replace").strip("\x00")
    return info


def is_sklight(adv):
    return (adv.local_name == ADV_NAME
            or SVC_ADV in (adv.service_uuids or [])
            or MFG_PASSWORD in adv.manufacturer_data)


def describe(data):
    """Human form of an fff2 state report."""
    if not data:
        return "?"
    k = data[0]
    if k == CMD_RGB and len(data) >= 4:
        return f"rgb({data[1]},{data[2]},{data[3]})"
    if k == CMD_WHITE and len(data) >= 2:
        return f"white {data[1]}"
    if k == CMD_POWER and len(data) >= 2:
        return "ON" if data[1] == 1 else "OFF"
    if k == CMD_SCENE and len(data) >= 2:
        n = data[1]
        name = SCENE_NAMES[n - 1] if 1 <= n <= 9 else "?"
        return f"scene {n} {name}"
    return data.hex()


def packet_from_command(cmd):
    """Build a packet from a plain dict: {"kind": "rgb", "r":..,"g":..,"b":..} |
    {"kind":"white","w":..} | {"kind":"scene","n":..} | {"kind":"power","on":bool}."""
    kind = cmd.get("kind")
    if kind == "rgb":
        return pkt_rgb(int(cmd["r"]), int(cmd["g"]), int(cmd["b"]))
    if kind == "white":
        return pkt_white(int(cmd["w"]))
    if kind == "scene":
        return pkt_scene(int(cmd["n"]))
    if kind == "power":
        return pkt_power(bool(cmd.get("on")))
    raise ValueError(f"unknown command kind {kind!r}")


# ----------------------------------------------------------------- lantern --
class Lantern:
    """One lantern: advertisement data, an optional open session, and a
    latest-wins command slot serviced by a worker task."""

    def __init__(self, mac, fleet=None):
        self.mac = mac.upper()
        self.fleet = fleet
        self.ble_device = None
        self.rssi = None
        self.password = None
        self.adv_name = None
        self.last_seen = 0.0
        self.client = None
        self.connected = False
        self.state = "unknown"
        self.error = None
        self.busy = False
        self.fails = 0
        self.pending = None            # (command_id, packet)
        self.event = asyncio.Event()
        self.lock = asyncio.Lock()

    @property
    def in_range(self):
        return self.ble_device is not None and time.time() - self.last_seen < 120

    def seen(self, dev, adv):
        self.ble_device = dev
        self.rssi = adv.rssi
        self.last_seen = time.time()
        info = decode_adv(adv)
        self.password = info.get("password", self.password)
        self.adv_name = info.get("name", self.adv_name)

    async def _write(self, char, data):
        props = self.client.services.get_characteristic(char).properties
        await self.client.write_gatt_char(char, data, response=("write" in props))

    def _on_report(self, _h, data):
        self.state = describe(bytes(data))

    def _on_disconnect(self, _c):
        self.connected = False
        log.info("%s disconnected", self.mac)

    async def connect(self):
        if self.ble_device is None:
            raise RuntimeError("not in range (not seen in scan)")
        await self.drop()
        c = BleakClient(self.ble_device, timeout=20, disconnected_callback=self._on_disconnect)
        await c.connect()
        self.client = c
        await c.start_notify(CHAR_NOTIFY, self._on_report)
        challenge = await c.read_gatt_char(CHAR_AUTH)
        resp = auth_response(self.mac, bytes(challenge))
        for _ in range(3):                      # the vendor app writes it three times
            await self._write(CHAR_AUTH, resp)
        await self._write(CHAR_TIME, time_bytes())
        try:
            await c.read_gatt_char(CHAR_TIMER)
        except Exception:  # noqa: BLE001 - optional, mirrors the app
            pass
        self.connected = True
        log.info("%s connected + handshake ok", self.mac)

    async def drop(self):
        c, self.client, self.connected = self.client, None, False
        if c is not None:
            try:
                await c.disconnect()
            except Exception:  # noqa: BLE001
                pass

    async def send(self, packet):
        """Send one packet, reusing the open session if the lantern kept it,
        reconnecting (fresh handshake) once if not. Returns True on success."""
        async with self.lock:
            self.busy = True
            try:
                for attempt in (1, 2):
                    try:
                        if not (self.client and self.client.is_connected and self.connected):
                            await self.connect()
                        await self._write(CHAR_CMD, packet)
                        await asyncio.sleep(0.35)       # let the state report arrive
                        self.fails, self.error = 0, None
                        log.info("%s <- %s ok (%s)", self.mac, packet.hex(), self.state)
                        return True
                    except Exception as e:  # noqa: BLE001
                        log.warning("%s send attempt %d failed: %s", self.mac, attempt, e)
                        self.error = str(e) or type(e).__name__
                        await self.drop()
                        if attempt == 1:
                            await asyncio.sleep(0.5)
                self.fails += 1
                return False
            finally:
                self.busy = False

    def queue(self, packet, command_id=None):
        """Latest wins: a newer packet replaces one that has not been sent yet."""
        if self.pending and self.fleet:
            self.fleet._result(self, self.pending[0], None, superseded=True)
        self.pending = (command_id, packet)
        self.event.set()

    async def worker(self):
        while True:
            await self.event.wait()
            self.event.clear()
            item, self.pending = self.pending, None
            if item is None:
                continue
            command_id, packet = item
            ok = await self.send(packet)
            if self.fleet:
                self.fleet._result(self, command_id, ok)

    def snapshot(self):
        return {
            "mac": self.mac,
            "rssi": self.rssi,
            "inRange": self.in_range,
            "connected": bool(self.connected),
            "busy": self.busy,
            "state": self.state,
            "error": self.error,
            "password": self.password,
            "name": self.adv_name,
        }


# ------------------------------------------------------------------- fleet --
class Fleet:
    """All lanterns this radio knows about, plus scanning and fan-out."""

    def __init__(self, known=(), on_note=None, on_result=None, on_new=None):
        self.lanterns = {}
        for m in known:
            self.lanterns[m.upper()] = Lantern(m, self)
        self.on_note = on_note          # (msg, ok) -> None  : human log line
        self.on_result = on_result      # (lantern, command_id, ok, superseded) -> None
        self.on_new = on_new            # (lantern) -> None  : first time a MAC is heard
        self.scanning = False
        self.loop = None
        self._workers = []

    # -- events -------------------------------------------------------------
    def note(self, msg, ok=True):
        log.info(msg) if ok else log.warning(msg)
        if self.on_note:
            self.on_note(msg, ok)

    def _result(self, lantern, command_id, ok, superseded=False):
        if self.on_result:
            self.on_result(lantern, command_id, ok, superseded)

    # -- lifecycle ------------------------------------------------------------
    async def start(self, scan_seconds=8):
        self.loop = asyncio.get_running_loop()
        for l in self.lanterns.values():
            self._workers.append(asyncio.create_task(l.worker()))
        asyncio.create_task(self.scan(scan_seconds))

    async def close(self):
        for l in self.lanterns.values():
            await l.drop()

    def _add(self, mac):
        l = Lantern(mac, self)
        self.lanterns[l.mac] = l
        self._workers.append(asyncio.create_task(l.worker()))
        self.note(f"new lantern {l.mac}")
        if self.on_new:
            self.on_new(l)
        return l

    # -- scanning -------------------------------------------------------------
    async def scan(self, seconds=6):
        if self.scanning:
            return
        self.scanning = True
        self.note(f"scanning {seconds:g}s ...")
        try:
            def cb(dev, adv):
                mac = dev.address.upper()
                if is_sklight(adv) or mac in self.lanterns:
                    l = self.lanterns.get(mac) or self._add(mac)
                    l.seen(dev, adv)

            async with BleakScanner(detection_callback=cb):
                await asyncio.sleep(seconds)
            n = sum(1 for l in self.lanterns.values() if time.time() - l.last_seen < seconds + 2)
            self.note(f"scan done: {n} lantern(s) in range", ok=n > 0)
        except Exception as e:  # noqa: BLE001
            log.exception("scan failed")
            self.note(f"scan failed: {e}", ok=False)
        finally:
            self.scanning = False

    # -- commands -------------------------------------------------------------
    def resolve(self, targets):
        """'all' -> every lantern in range; list of MACs -> those Lantern objects."""
        if targets == "all" or targets is None:
            return [l for l in self.lanterns.values() if l.in_range]
        out = []
        for m in targets:
            l = self.lanterns.get(str(m).upper())
            if l is not None:
                out.append(l)
        return out

    def apply(self, targets, packet, command_id=None):
        """Queue a packet for the targets. Returns (queued_macs, skipped_macs)."""
        queued, skipped = [], []
        for l in self.resolve(targets):
            if l.ble_device is None:
                skipped.append(l.mac)
                self._result(l, command_id, False)
                continue
            l.queue(packet, command_id)
            queued.append(l.mac)
        return queued, skipped

    def snapshot(self):
        return [l.snapshot() for l in sorted(self.lanterns.values(), key=lambda x: x.mac)]
