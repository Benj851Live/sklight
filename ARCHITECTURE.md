# SKLight: architecture in one page

A Home Assistant custom integration for the Honeywell / Sky Rich Star "SKLight" Bluetooth LED lanterns. It adds one `light` entity per lantern, with RGB colour, warm white and nine built-in scenes, and talks to the lantern over Bluetooth Low Energy through Home Assistant's own Bluetooth stack. It runs inside Home Assistant; you install it by copying `homeassistant/custom_components/sklight` into the `custom_components` folder of the Home Assistant configuration and restarting. The repository also holds stand-alone command-line, web and agent tools that share the same protocol (see section 1).

## 1. Entry points

| What starts | Where | When it runs |
|---|---|---|
| Integration description | `homeassistant/custom_components/sklight/manifest.json` | Read by Home Assistant at start; declares the domain, the config flow and the Bluetooth match rules (local name or manufacturer id) |
| Discovery by Bluetooth | `homeassistant/custom_components/sklight/config_flow.py:SKLightConfigFlow.async_step_bluetooth` | When Home Assistant hears an advertisement that matches the manifest; then `async_step_bluetooth_confirm` asks the user to confirm |
| Manual add | `homeassistant/custom_components/sklight/config_flow.py:SKLightConfigFlow.async_step_user` | When the user picks "Add integration"; lists lanterns Home Assistant has heard and not yet configured |
| Set up one lantern | `homeassistant/custom_components/sklight/__init__.py:async_setup_entry` | Once per configured lantern, at Home Assistant start or right after it is added |
| Remove one lantern | `homeassistant/custom_components/sklight/__init__.py:async_unload_entry` | When the entry is unloaded, reloaded or deleted |
| Create the light entity | `homeassistant/custom_components/sklight/light.py:async_setup_entry` | Right after the setup above, through the light platform |
| Turn on / change | `homeassistant/custom_components/sklight/light.py:SKLightLight.async_turn_on` | Each `light.turn_on` service call for the entity |
| Turn off | `homeassistant/custom_components/sklight/light.py:SKLightLight.async_turn_off` | Each `light.turn_off` service call |
| Stand-alone tools (not part of the integration) | `sklight.py:main`, `sklight_ui.py:main`, `sklight_agent.py:main`, built by `build/build.ps1` | Started by hand; they use `sklight_core.py`, not the integration code |

No timer, background job or update method is defined for the integration. `homeassistant/custom_components/sklight/manifest.json` says `local_polling`, but `homeassistant/custom_components/sklight/light.py` has no update method: the state shown is assumed from the last command and its report (`_attr_assumed_state`).

## 2. One run, end to end

A user turns a lantern on, with no colour or brightness given.

1. Home Assistant (outside this repository) receives `light.turn_on` and calls `homeassistant/custom_components/sklight/light.py:SKLightLight.async_turn_on` with no extra arguments.
2. With no effect, white, colour or brightness argument, the last branch applies: if the entity state is off or not known yet it calls `homeassistant/custom_components/sklight/device.py:SKLightDevice.set_power` with `True`. If the state is already on it returns without sending anything.
3. `set_power` builds the 7-byte packet with `homeassistant/custom_components/sklight/device.py:packet` (command byte `CMD_POWER` from `homeassistant/custom_components/sklight/const.py`) and passes it to `homeassistant/custom_components/sklight/device.py:SKLightDevice.send`.
4. `send` needs the Bluetooth device object that `homeassistant/custom_components/sklight/__init__.py:async_setup_entry` stored and keeps fresh in its `_seen` callback; without one it raises an error. It takes a per-lantern lock so only one session runs at a time.
5. It opens the connection with `establish_connection` (from `bleak_retry_connector`, outside this repository), up to six attempts, through whichever Bluetooth adapter or proxy Home Assistant uses.
6. Handshake: it starts notifications on `CHAR_NOTIFY`, reads the challenge from `CHAR_AUTH`, writes the answer from `homeassistant/custom_components/sklight/device.py:auth_response` three times, writes the clock from `time_bytes` to `CHAR_TIME`, and reads `CHAR_TIMER` (a failure there is ignored).
7. It writes the packet to `CHAR_CMD` with `SKLightDevice._write` (with a write response when the characteristic offers one), waits briefly, and disconnects in a `finally` block.
8. Reports received on `CHAR_NOTIFY` are parsed after the disconnect by `homeassistant/custom_components/sklight/device.py:SKLightState.apply`; `set_power` then records the lantern as on.
9. Back in `async_turn_on`, `_sync_from_state` copies the state into the entity and `async_write_ha_state` publishes it. Errors from steps 4 to 7 are not caught in the integration; they reach Home Assistant as a failed service call.

## 3. Data

- No database. Home Assistant stores each configured lantern as a config entry holding two values: the Bluetooth address and a display name (`homeassistant/custom_components/sklight/config_flow.py:SKLightConfigFlow._create`). The entry's unique id is the address.
- In memory only: `hass.data["sklight"]` maps each entry id to its `SKLightDevice`, whose `SKLightState` holds the last known on/off, mode, colour, white level and scene.
- Dialog texts for the config flow are in `homeassistant/custom_components/sklight/translations/en.json`. The integration writes no files of its own.
- The stand-alone tools write `sklight-ui.json` (not in git), `sklight-ui.log` (not in git) and `sklight-agent.log` (not in git) next to the program, and the agent reads `agent.key` (not in git) and `agent.server` (not in git) from the same place.

## 4. Security controls

| Control | Where | Switched on by | Proved by |
|---|---|---|---|
| Sign-in | not present: no users here; Home Assistant decides who may call a service | n/a | no test |
| Session cookie | not present: no web server here | n/a | no test |
| Cross-site request check (CSRF) | not present: no web server here | n/a | no test |
| Rate limits | not present: none in this code | n/a | no test |
| Security headers | not present: no web server here | n/a | no test |
| Secret handling | `homeassistant/custom_components/sklight/config_flow.py:SKLightConfigFlow._create` | The config entry stores only the address and a name; no key or password is stored. The lantern's advertised app password is decoded by `homeassistant/custom_components/sklight/device.py:decode_adv` and shown as a state attribute by `homeassistant/custom_components/sklight/light.py:SKLightLight.extra_state_attributes`; `docs/protocol.md` says it is never sent to the lantern | no test |
| Input validation | `homeassistant/custom_components/sklight/device.py:packet`, `homeassistant/custom_components/sklight/device.py:SKLightDevice.set_white`, `homeassistant/custom_components/sklight/config_flow.py:SKLightConfigFlow.async_step_user` | Always: each packet byte is masked to 0-255; white level is kept between `WHITE_FLOOR` and 255; the manual add form accepts only an address from the discovered list; the scene number comes from the fixed effect list | no test |
| Outbound-address allow-list | not present: no network calls here | n/a | no test |
| Development bypass | not present: no such switch | n/a | no test |
| Lantern handshake | `homeassistant/custom_components/sklight/device.py:auth_response`, used in `homeassistant/custom_components/sklight/device.py:SKLightDevice.send` | On every Bluetooth session, before any command (the challenge-response is described in `docs/protocol.md`) | no test |
| Discovery filter | `homeassistant/custom_components/sklight/config_flow.py:_is_sklight`, `homeassistant/custom_components/sklight/manifest.json` | Only devices with the local name or the manufacturer id are offered; only connectable ones | no test |
| One session per lantern | `homeassistant/custom_components/sklight/device.py:SKLightDevice.send` | Always: an `asyncio.Lock` per lantern; connection retries capped at six | no test |
| Stand-alone web UI access | `sklight_ui.py:Handler._auth`, `sklight_ui.py:main` | Always: listens on the loopback interface only; every request needs a random per-run token, compared with `secrets.compare_digest` | `tests/test_ui_access_token.py`, `tests/test_ui_request_checks.py`; the full list of controls and gaps is in `SECURITY.md` |
| Stand-alone agent key | `sklight_agent.py:http`, `sklight_agent.py:main` | The key is sent as a bearer header on each request; it comes from a flag, an environment variable, a key file or `agent.key` (not in git), which `.gitignore` excludes | no test |

## 5. Other systems it calls

- Home Assistant's `bluetooth` integration (`homeassistant/custom_components/sklight/manifest.json` lists `bluetooth_adapters` as a dependency): used in `homeassistant/custom_components/sklight/__init__.py:async_setup_entry` and `homeassistant/custom_components/sklight/light.py:SKLightLight.available` for device lookup, callbacks and presence. It may use a local adapter or a remote Bluetooth proxy.
- `bleak` and `bleak_retry_connector`: imported in `homeassistant/custom_components/sklight/device.py`. `homeassistant/custom_components/sklight/manifest.json` lists no requirements, so they must come with Home Assistant.
- The lanterns themselves, over Bluetooth Low Energy (wire format in `docs/protocol.md`).
- The stand-alone agent calls a web server of the user's choice at `/api/agent/poll` and `/api/agent/report` (`sklight_agent.py:Agent.poll_loop`, `sklight_agent.py:Agent.report_loop`; contract in `docs/agent-protocol.md`). The integration does not use it.

## 6. Tests

`tests/` holds tests for the protocol code, the lantern session rules and the web page's access checks (run `python -m pytest`; see the README). They do not cover the integration. A change to the integration is checked by hand: copy the folder into a Home Assistant test instance, restart, add a lantern within about 10 feet (the range the README gives) and try on, off, colour, white and a scene. The integration modules import `homeassistant` at the top, so they cannot be imported without it. The protocol code is duplicated: `sklight_core.py` serves the stand-alone tools and `homeassistant/custom_components/sklight/device.py` plus `homeassistant/custom_components/sklight/const.py` serve the integration. Change both when the protocol changes.

## 7. Apply a security update

- Pinned versions: `requirements.txt` holds `bleak>=0.21`, a lower bound, for the stand-alone tools only. `homeassistant/custom_components/sklight/manifest.json` has an empty `requirements` list, so the integration uses the `bleak` and `bleak_retry_connector` that come with the Home Assistant install. No lock file and no vendored (copied-in) library folder exist here.
- For the stand-alone tools: change the bound in `requirements.txt`, create a fresh virtual environment, run `pip install -r requirements.txt`, run `python sklight.py scan` near a lantern, rebuild the executables with `build/build.ps1` (it needs `pyinstaller` too), then check `pip show bleak` for the version in use.
- For the integration: update Home Assistant itself, restart it, add or reload a lantern and try it as in section 6. Confirm the version in the Home Assistant environment.

## 8. Deploy and roll back

- Integration: the README says to copy `homeassistant/custom_components/sklight` into `config/custom_components/` and restart Home Assistant. The version is in `homeassistant/custom_components/sklight/manifest.json` (`version`).
- Stand-alone tools: `build/build.ps1` builds three Windows executables into `build/dist`; the README says prebuilt ones are on the Releases page. Otherwise run the Python files directly.
- Roll back: the repository shows no roll-back steps. Keep the previous copy of the folder (or an earlier git checkout) and copy it back, then restart.
