# Security controls

This is the list of every protection in this repository: where it lives, what switches it on, and the test
that proves it. "No test" means nothing in `tests/` proves it; the next section lists the gaps in plain words.

Two parts are covered. The stand-alone tools (`sklight.py`, `sklight_ui.py`, `sklight_agent.py`, all using
`sklight_core.py`) and the Home Assistant integration in `homeassistant/custom_components/sklight`. The
integration runs inside Home Assistant, which decides who may call a service; its modules import
`homeassistant` and cannot be loaded by the tests here.

Run the tests: `python -m pytest` (see the README).

## Controls

| Control | File and function | Switched on by | Test that proves it |
|---|---|---|---|
| Access token on every request to the local web page | `sklight_ui.py`, `Handler._auth` (called first in `do_GET` and `do_POST`) | Always. A random token is made at each start (`TOKEN`) and put in the page address | `tests/test_ui_access_token.py` (right token let through, anything else answered 403); `tests/test_ui_request_checks.py::test_every_route_needs_the_token_even_one_that_does_not_exist` |
| Changing requests are refused without the token and then have no effect (this is the only cross-site check: another web page in the browser cannot know the token) | `sklight_ui.py`, `Handler.do_GET` (`/api/scan`, `/api/quit`), `Handler.do_POST` (`/api/set`, `/api/label`, `/api/preset`) | Always | `tests/test_ui_request_checks.py::test_a_changing_request_without_the_token_is_refused_and_does_nothing`, `::test_a_changing_request_with_a_wrong_token_is_refused_and_does_nothing`, `::test_the_same_request_with_the_token_does_its_work` (control), `::test_the_token_is_only_read_from_the_address_not_from_the_body`, `::test_route_list_matches_the_code` (fails when a route is added unlisted) |
| Token compared in constant time | `sklight_ui.py`, `Handler._auth` (`secrets.compare_digest`) | Always | Behaviour is tested (see the first row); the constant-time property itself has no test |
| Web page listens on this computer only | `sklight_ui.py`, `main` (`ThreadingHTTPServer` bound to the loopback address) | Always; only the port can be chosen (`--port`) | No test (starting the server is not tested) |
| Access token kept out of the log | `sklight_ui.py`, `Handler.log_message` (no per-request line, because the page address carries the token) | Always | No test |
| Only five kinds of command are built, with values kept in range | `sklight_core.py`, `packet_from_command`, `pkt`, `pkt_rgb`, `pkt_white`, `pkt_power`, `pkt_scene` | Always; used by the web page and by the agent | `tests/test_core_protocol.py::test_packet_from_command_refuses_any_other_kind`, `::test_packet_from_command_builds_each_allowed_kind`, `::test_packet_from_command_clamps_values`, `::test_pkt_masks_payload_bytes_to_eight_bits`, `::test_white_level_is_kept_between_the_floor_and_255`, `::test_scene_number_is_kept_between_1_and_9`, `::test_every_packet_the_allow_list_can_build_is_seven_bytes_with_a_known_command` |
| A bad command from the server is reported back, not run | `sklight_agent.py`, `Agent.poll_loop` (a command that fails `packet_from_command` gets a "bad command" result) | Always | No test of the agent loop; the refusal it relies on is proved in the row above |
| Handshake with the lantern before any command | `sklight_core.py`, `auth_response`, `Lantern.connect` (home-assistant copy: `homeassistant/custom_components/sklight/device.py`, `auth_response`, `SKLightDevice.send`) | Every Bluetooth session | `tests/test_core_protocol.py::test_auth_response_known_answer`, `::test_auth_response_refuses_a_short_challenge`, `::test_auth_response_refuses_a_short_mac` (the standalone copy only; the integration copy has no test) |
| One command at a time per lantern, one retry, then a plain error | `sklight_core.py`, `Lantern.send` (a lock per lantern, two attempts) | Always | `tests/test_lantern_session.py::test_send_gives_up_after_two_attempts_and_remembers_why`, `::test_send_reconnects_once_after_a_failed_write_and_then_succeeds`, `::test_a_newer_command_replaces_one_not_yet_sent` |
| Commands go only to lanterns this radio heard | `sklight_core.py`, `Fleet.resolve`, `Fleet.apply` | Always | `tests/test_lantern_session.py::test_resolve_all_means_only_lanterns_in_range`, `::test_resolve_by_address_ignores_case_and_unknown_addresses`, `::test_apply_queues_for_a_lantern_that_was_heard_and_skips_one_that_was_not` |
| Agent key sent as a bearer header and kept out of the repository | `sklight_agent.py`, `http`, `main` (key from `--key`, the environment, `--key-file` or `agent.key`); `.gitignore` excludes `*.key` | The key is given when the agent is started | No test |
| Settings file kept out of the repository | `.gitignore` excludes `sklight-ui.json`; `sklight_ui.py`, `load_cfg`, `save_cfg` | Always | No test |
| Home Assistant integration stores no secret | `homeassistant/custom_components/sklight/config_flow.py`, `SKLightConfigFlow._create` (address and name only) | Always | No test (needs Home Assistant) |
| Home Assistant discovery filter and one session per lantern | `homeassistant/custom_components/sklight/config_flow.py`, `_is_sklight`; `manifest.json`; `device.py`, `SKLightDevice.send` (a lock per lantern) | Always | No test (needs Home Assistant) |

## Known gaps (for the owner, nothing here has been changed)

These were found while writing the tests. They are listed, not fixed, because this work changes no behaviour.

1. **No security headers.** No answer from the web page carries `X-Content-Type-Options`, `X-Frame-Options`,
   `Content-Security-Policy` or `Referrer-Policy`. `tests/test_ui_request_checks.py` lists every answer in
   `ANSWERS_WITHOUT_SECURITY_HEADERS`; the test fails when a listed answer gains the headers (delete its line)
   and when an unlisted answer lacks them. A `Referrer-Policy` matters most: the page address carries the token.
2. **Two addresses that change something answer GET.** `/api/scan` (starts the radio) and `/api/quit` (closes the
   app) are reached by GET, so they are guarded by the token only. A `POST` for them would be the usual practice.
3. **No Origin or Host check.** The token is the only cross-site guard. The page also keeps it in the browser's
   local storage and in the address (browser history).
4. **Request body size is not limited.** `do_POST` reads as many bytes as `Content-Length` says before parsing.
5. **The agent does not insist on an encrypted server address.** `--server` is used as given; a key sent to an
   address starting `http://` travels in the clear. A key given with `--key` is visible to other users of the
   same computer in the process list; `--key-file` or the environment avoids that.
6. **Not tested:** binding to the loopback address only, the constant-time compare, the log silence, the agent
   loop, and every part of the Home Assistant integration.

## How the access tests were checked

The refusal tests were run against a scratch copy of `sklight_ui.py` in which `_auth` always allowed the
request: 12 of the 31 tests in `tests/test_ui_request_checks.py` failed, so the tests do detect a missing check.
