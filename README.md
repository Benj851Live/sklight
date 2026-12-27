# sklight

Control **Honeywell / Sky Rich Star "SKLight" Bluetooth LED lanterns** without
the discontinued vendor app.

The *Honeywell LED Lighting* app (by Quanxin Lighting, package
`com.ceibacity.rgb_honeywell`) was pulled from both app stores in 2026, which
left owners of the Honeywell LED Outdoor Color-Changing Wall Lantern
(model **BT0312AA0820**, FCC ID 2AP2LBT0312AA0820) with no way to change the
colour, stop an animation, or even turn the lights off except at the wall
switch. This project recovers the Bluetooth protocol from the app and gives
you four ways to use it:

| Tool | What it is |
|---|---|
| `sklight.py` | Command line: scan, set colour / white / scene, on / off |
| `sklight_ui.py` | Local web UI with a colour wheel, white slider, scenes, presets, per-lantern or all-at-once control |
| `sklight_agent.py` | Bridge that lets a remote web server (and therefore phones) drive the lanterns through any PC or Pi with Bluetooth that sits near them |
| `homeassistant/` | A Home Assistant custom integration (light entity with RGB, white and scene effects) |

Also works with the Westinghouse *Smart Landscape* and "Smart Garden Lighting"
clones that share the firmware (`com.ceibacity.rgb`, `com.ceibacity.rgb_zhongxing`).

## Important limits

- **Range is short, about 10 feet.** The lanterns have a weak radio inside a
  die-cast housing. Stand near them.
- **Windows or Linux only, not iOS.** The handshake needs the lantern's real
  Bluetooth MAC address, which iOS hides from apps. Phones can still control
  the lights through `sklight_agent.py` plus a server (see below).
- **Colour has no separate dimmer.** Brightness for a colour is done by
  scaling the RGB values. Warm white has its own level with a firmware floor
  of 86.
- **State is assumed.** The lantern echoes a report after each command; there
  is no way to read its state without sending something.
- **The "password" is cosmetic.** The app's 4-digit password is broadcast
  (obfuscated) in the advertisement and is never sent to the lamp. It only
  gated the app's own UI. The tools show it for completeness.

## Install

```
pip install bleak
```

Python 3.9 or newer. On Linux you may need `bluez` and permission to use the
adapter (add your user to the `bluetooth` group, or run with `sudo`).

Windows users who don't want Python can use the prebuilt `sklight.exe`,
`sklight-ui.exe` and `sklight-agent.exe` from the Releases page (built with
PyInstaller from these exact sources; see `build/build.ps1`).

## Command line

```
python sklight.py scan                 # list lanterns in range, signal, app password
python sklight.py white                # every lantern -> full warm white
python sklight.py white --level 120    # dimmer warm white (86..255)
python sklight.py rgb 255 0 0          # solid colour
python sklight.py scene 6              # built-in animation 1-9
python sklight.py on | off
python sklight.py ... --mac AA:BB:CC:DD:EE:FF   # one lantern only
```

Built-in scenes, as named in the original app:

| # | Name | # | Name | # | Name |
|---|---|---|---|---|---|
| 1 | Glimmer | 4 | Wink | 7 | Patriotic |
| 2 | Flash | 5 | Vivid | 8 | Spring |
| 3 | Dazzle | 6 | Spectrum | 9 | Christmas |

## Local web UI

```
python sklight_ui.py
```

A console window prints a local address and your browser opens it. Tap
**All lanterns** or tap individual lantern chips to choose which ones you are
driving, then drag on the colour wheel (live while dragging), use the
warm-white slider, scenes, or presets. Right-click a lantern or a scene to
rename it. Names and presets are saved in `sklight-ui.json` next to the
program; problems are logged to `sklight-ui.log`.

The UI keeps a Bluetooth session open after each command when the lantern
allows it, so colour dragging is fast; if a lantern drops the link, the next
command reconnects and repeats the handshake automatically. **Quit** releases
the lanterns so another controller (for example Home Assistant) can reach them.

## Phones and remote control: the agent

Web pages on phones cannot do the handshake, and a server in a rack is out
of radio range. The agent bridges the gap:

```
python sklight_agent.py --server https://lights.example.com --key YOUR_AGENT_KEY
```

Run it on any machine with Bluetooth that sits within ~10 feet of the
lanterns. Instead of flags you can drop two one-line files next to the
program: `agent.server` (the URL) and `agent.key` (the key), so a
double-click starts it. A Raspberry Pi Zero 2 W on a porch outlet is ideal for an
always-on setup; a laptop works for occasional use. The agent long-polls the
server for commands, executes them, and reports each lantern's signal and
state back. The server side is a tiny two-endpoint contract described in
[docs/agent-protocol.md](docs/agent-protocol.md); implement it in your own
web app with whatever authentication you already use.

## Home Assistant

Copy `homeassistant/custom_components/sklight` into your HA `config/
custom_components/` directory and restart. Lanterns heard by any HA Bluetooth
radio (including ESPHome Bluetooth proxies) are offered for discovery. Each
becomes a `light` entity with RGB and white colour modes and the nine scenes
as effects. Because of the short range, an ESPHome Bluetooth proxy placed
near the lanterns is usually what makes this reliable.

## Protocol

See [docs/protocol.md](docs/protocol.md) for the advertisement format, GATT
characteristics, challenge-response handshake, and command bytes. In short:
read a challenge from `fff3`, answer with two XOR bytes derived from the
lantern's MAC, write the clock to `fff6`, then send 7-byte `FA xx ...`
packets to `fff1`.

## Tests

The tests in `tests/` cover the parts that need no Bluetooth radio: packet
building, the handshake answer, advertisement decoding, state reports, the
allow-list of commands, the web UI's access-token check and the retry
behaviour of a lantern session (against a stand-in for the Bluetooth
library). Install the requirements plus pytest and run it from the top
folder:

    pip install -r requirements.txt pytest
    python -m pytest

No lantern or radio is needed.

## Legal

Independent project, not affiliated with Honeywell, Resideo, Sky Rich Star,
Quanxin Lighting or ceibacity. Protocol recovered by inspecting the
publicly distributed app for interoperability with hardware the author owns.

### Licence

Free for personal, hobby, educational and other noncommercial use, including changing it and sharing it
([PolyForm Noncommercial 1.0.0](LICENSE)). **Selling it, putting it in a product or service, or any other
commercial use needs written permission first**: open an issue on this repository to ask for a commercial
licence. This applies from version 2.0.0 on. Copies published earlier, including v1.0.0,
were released under the MIT licence and keep it. Other people's packages inside the Windows programs keep
their own licences; see `THIRD-PARTY-NOTICES.txt` on the Releases page.
