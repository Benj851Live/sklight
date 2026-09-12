# SKLight BLE protocol

Honeywell / Sky Rich Star colour-changing wall lanterns and firmware-sharing
clones. Recovered in 2026 from the Android app `com.ceibacity.rgb_honeywell`
v2.2.3 after Apple and Google delisted it. Same firmware family: Westinghouse
Smart Landscape (`com.ceibacity.rgb`) and "Smart Garden Lighting"
(`com.ceibacity.rgb_zhongxing`), all by Quanxin Lighting. Hardware: FCC ID
2AP2LBT0312AA0820, model BT0312AA0820, grantee Sky Rich Star Limited,
Bluetooth 4.0, Nordic-style DFU service present.

Reference implementation: [`sklight_core.py`](../sklight_core.py).

## Advertisement

| Field | Value |
|---|---|
| Local name | `SKLight` |
| Service UUID in adv | `0000fff4-…` |
| Manufacturer data 0x3111 | 12 bytes `d`; **password = `d[8+i] XOR d[2+i]`, i=0..3** (ASCII); `d[6]` = device type |
| Manufacturer data 0x4360 | ASCII device name (default `Light`) |

The app never sends the password to the lamp. It reads it out of the
advertisement and only uses it to gate its own UI. Default is `1234`; the
manual's photocell trick (cover/uncover the sensor 5× in 20 s until it flashes
red) resets it.

## GATT

Service `0000fff0`:

| Char | Role |
|---|---|
| `fff1` | write: 7-byte command packets |
| `fff2` | notify: state reports |
| `fff3` | read challenge / write auth response |

Service `0000fff4`:

| Char | Role |
|---|---|
| `fff5` | "beat" (heartbeat; not needed in practice) |
| `fff6` | write clock `[weekday(0=Mon) HH mm ss]` |
| `fff7` | read/write timer schedule |
| `fff8` | read status / write password change (12 bytes) |
| `fff9` | read/write name |

## Handshake (must precede commands)

1. Enable notifications on `fff2`.
2. Read `fff3` → `r` (≥4 bytes).
3. Let `m` = the lamp's own MAC (6 bytes, adv address order). Write to `fff3`
   the 14 bytes `[m0^m1^m2^r0^r1, m3^m4^m5^r2^r3, FF ×12]`. The app writes it
   three times.
4. Write the clock to `fff6`.

iOS cannot do step 3 (no MAC access), which is why the tools are PC/Pi only.

## Commands (write to `fff1`)

| Packet | Meaning |
|---|---|
| `FA 01 R G B 00 00` | solid colour (no separate brightness; scale R,G,B) |
| `FA 02 W 00 00 00 00` | warm white, `W` 86..255 (app floor 86; `FF` = full) |
| `FA 03 01 00 00 00 00` / `FA 03 00 …` | power on / off |
| `FA 04 n 00 00 00 00` | built-in scene `n` = 1..9 |

Scene names from the app's string table: 1 Glimmer, 2 Flash, 3 Dazzle,
4 Wink, 5 Vivid, 6 Spectrum, 7 Patriotic, 8 Spring, 9 Christmas.

State report on `fff2`: `01 R G B` colour, `02 W` white, `03 01`/`03 00`
on/off, `04 n` scene. It arrives shortly after each command; there is no
unsolicited state read.

## Sessions

The lantern accepts one central at a time. It keeps a session open across
commands; if it drops (range, interference), reconnect and repeat the
handshake. Practical range is about 10 feet because of the housing.
