# Agent protocol

`sklight_agent.py` lets a web server that is out of Bluetooth range control
lanterns through a small machine that is in range. The server implements two
JSON endpoints; the agent authenticates with a bearer key the server issued.

```
Phone/browser ──HTTPS──▶ your server ◀──long-poll── sklight_agent ──BLE──▶ lanterns
```

All requests from the agent carry `Authorization: Bearer <key>`.

## `GET /api/agent/poll?wait=<seconds>`

Long-poll. The server holds the request until a command is queued or `wait`
seconds pass (the agent asks for 25), then answers:

```json
{
  "commands": [
    {"id": "c17", "targets": "all", "kind": "rgb", "r": 255, "g": 0, "b": 0},
    {"id": "c18", "targets": ["AA:BB:CC:DD:EE:02"], "kind": "white", "w": 200}
  ],
  "scan": false
}
```

- `targets` is `"all"` (every lantern the agent currently hears) or a list of
  MAC addresses.
- `kind` is one of `rgb` (`r`,`g`,`b` 0..255), `white` (`w` 86..255),
  `scene` (`n` 1..9), `power` (`on` true/false).
- `scan: true` asks the agent to rescan for lanterns now.

Commands to the same lantern are latest-wins on the agent: if two arrive
before the first is sent, the earlier one is reported as `superseded`.

## `POST /api/agent/report`

Sent every few seconds and immediately after any result:

```json
{
  "agent": {"name": "porch-pi", "version": "1.0.0", "platform": "Linux-6.6-aarch64", "scanning": false},
  "lanterns": [
    {"mac": "AA:BB:CC:DD:EE:01", "rssi": -71, "inRange": true, "connected": true,
     "busy": false, "state": "rgb(255,0,0)", "error": null, "password": "1234", "name": "Light"}
  ],
  "results": [
    {"id": "c17", "mac": "AA:BB:CC:DD:EE:01", "ok": true, "superseded": false, "state": "rgb(255,0,0)", "error": null}
  ]
}
```

The server should treat the most recent report's timestamp as "agent online"
and show lanterns as unreachable when no report has arrived for a while
(the agent reports at least every 3 seconds).

## Security notes

- Issue one random key per agent (32+ bytes) and compare it in constant time.
- These endpoints are the only ones the agent needs; keep them separate from
  your user-facing authentication so a leaked agent key cannot read anything
  but its own command queue.
- The agent never accepts inbound connections.
