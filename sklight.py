#!/usr/bin/env python3
"""
sklight.py - command-line control of "SKLight" Bluetooth LE lanterns
(Honeywell LED Outdoor Color-Changing Wall Lantern BT0312AA0820 and clones)
without the discontinued vendor app.

Run within ~10 ft of the lanterns; their radio is weak.

    python sklight.py scan                 # list lanterns, signal, app password
    python sklight.py white                # every lantern in range -> full warm white
    python sklight.py white --level 120    # dimmer warm white (firmware floor is 86)
    python sklight.py rgb 255 0 0          # solid colour
    python sklight.py scene 6              # built-in animation 1-9 (6 = Spectrum)
    python sklight.py on | off
    python sklight.py ... --mac AA:BB:CC:DD:EE:FF   # one lantern instead of all

Needs python3 + bleak. Windows and Linux. Not iOS: the handshake needs the
lantern's real MAC address, which iOS hides.
"""

import argparse
import asyncio
import logging
import sys

from bleak import BleakScanner

from sklight_core import (
    ADV_NAME,
    SCENE_NAMES,
    Lantern,
    decode_adv,
    is_sklight,
    pkt_power,
    pkt_rgb,
    pkt_scene,
    pkt_white,
)


async def scan(seconds, want_mac=None):
    found = {}

    def cb(dev, adv):
        if is_sklight(adv) or (want_mac and dev.address.upper() == want_mac):
            found[dev.address.upper()] = (dev, adv)

    async with BleakScanner(detection_callback=cb):
        await asyncio.sleep(seconds)
    return found


async def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["scan", "white", "rgb", "scene", "on", "off"])
    ap.add_argument("args", nargs="*", type=int)
    ap.add_argument("--level", type=int, default=255, help="white brightness 86-255")
    ap.add_argument("--mac", help="target one lantern (default: every SKLight found)")
    ap.add_argument("--seconds", type=float, default=8, help="scan window")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.WARNING, format="%(levelname)s %(message)s")

    want = a.mac.upper() if a.mac else None
    print(f"scanning {a.seconds:g}s for {ADV_NAME} lanterns ...")
    found = await scan(a.seconds, want)
    if not found:
        print("none found - move closer (they need ~10 ft) and make sure Bluetooth is on")
        return 1
    for mac, (dev, adv) in sorted(found.items(), key=lambda kv: -(kv[1][1].rssi or -999)):
        info = decode_adv(adv)
        print(
            f"  {mac}  rssi={adv.rssi:>4}  name={info.get('name', adv.local_name)!r}"
            f"  password={info.get('password', '?')}"
        )
    if a.action == "scan":
        return 0

    if a.action == "white":
        packet = pkt_white(a.level)
    elif a.action == "rgb":
        if len(a.args) != 3:
            ap.error("rgb needs R G B")
        packet = pkt_rgb(*a.args)
    elif a.action == "scene":
        if len(a.args) != 1:
            ap.error("scene needs a number 1-9: " + ", ".join(f"{i + 1}={n}" for i, n in enumerate(SCENE_NAMES)))
        packet = pkt_scene(a.args[0])
    elif a.action == "on":
        packet = pkt_power(True)
    else:
        packet = pkt_power(False)

    targets = [found[want]] if want and want in found else list(found.values())
    rc = 0
    for dev, adv in targets:
        l = Lantern(dev.address)
        l.seen(dev, adv)
        print(f"  {l.mac}: sending {a.action} ...", end=" ", flush=True)
        ok = await l.send(packet)
        await l.drop()
        if ok:
            print(f"ok ({l.state})")
        else:
            rc = 1
            print(f"FAILED: {l.error}")
    return rc


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
