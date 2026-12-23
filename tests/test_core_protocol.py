"""Tests for the pure parts of sklight_core: packet building, the handshake answer,
advertisement decoding, state reports and the command allow-list.

None of these touch Bluetooth: they only call functions with plain bytes and numbers.
"""

import datetime
from types import SimpleNamespace

import pytest

import sklight_core as core

# ------------------------------------------------------------------ packets --


def test_pkt_is_seven_bytes_starting_with_fa():
    assert core.pkt(0x01, 1, 2, 3) == bytes([0xFA, 0x01, 1, 2, 3, 0, 0])


def test_pkt_masks_payload_bytes_to_eight_bits():
    assert core.pkt(0x01, 256, 257, -1) == bytes([0xFA, 0x01, 0, 1, 255, 0, 0])


def test_rgb_packet():
    assert core.pkt_rgb(10, 20, 30) == bytes([0xFA, 0x01, 10, 20, 30, 0, 0])


@pytest.mark.parametrize(
    "level, expected",
    [(255, 255), (200, 200), (86, 86), (85, 86), (0, 86), (-50, 86), (300, 255)],
)
def test_white_level_is_kept_between_the_floor_and_255(level, expected):
    assert core.pkt_white(level) == bytes([0xFA, 0x02, expected, 0, 0, 0, 0])


def test_white_defaults_to_full():
    assert core.pkt_white() == bytes([0xFA, 0x02, 255, 0, 0, 0, 0])


def test_power_packets():
    assert core.pkt_power(True) == bytes([0xFA, 0x03, 1, 0, 0, 0, 0])
    assert core.pkt_power(False) == bytes([0xFA, 0x03, 0, 0, 0, 0, 0])


@pytest.mark.parametrize("scene, expected", [(1, 1), (9, 9), (5, 5), (0, 1), (-3, 1), (10, 9), (99, 9)])
def test_scene_number_is_kept_between_1_and_9(scene, expected):
    assert core.pkt_scene(scene) == bytes([0xFA, 0x04, expected, 0, 0, 0, 0])


def test_there_is_a_name_for_every_scene():
    assert len(core.SCENE_NAMES) == 9


# ---------------------------------------------------------------- handshake --


def test_auth_response_known_answer():
    mac = "AA:BB:CC:DD:EE:FF"
    challenge = bytes([1, 2, 3, 4])
    answer = core.auth_response(mac, challenge)
    # first byte: AA ^ BB ^ CC ^ 01 ^ 02, second byte: DD ^ EE ^ FF ^ 03 ^ 04, then twelve FF
    assert answer == bytes([0xDE, 0xCB]) + b"\xff" * 12
    assert len(answer) == 14


def test_auth_response_accepts_dashes_and_lower_case():
    challenge = bytes([9, 8, 7, 6])
    assert core.auth_response("aa-bb-cc-dd-ee-ff", challenge) == core.auth_response("AA:BB:CC:DD:EE:FF", challenge)


def test_auth_response_ignores_challenge_bytes_after_the_fourth():
    mac = "AA:BB:CC:DD:EE:FF"
    assert core.auth_response(mac, bytes([1, 2, 3, 4, 5, 6])) == core.auth_response(mac, bytes([1, 2, 3, 4]))


def test_auth_response_refuses_a_short_challenge():
    with pytest.raises(ValueError):
        core.auth_response("AA:BB:CC:DD:EE:FF", bytes([1, 2, 3]))


def test_auth_response_refuses_a_short_mac():
    with pytest.raises(ValueError):
        core.auth_response("AA:BB:CC:DD:EE", bytes([1, 2, 3, 4]))


def test_time_bytes_are_weekday_hour_minute_second():
    monday_morning = datetime.datetime(2026, 1, 5, 7, 8, 9)  # a Monday
    assert core.time_bytes(monday_morning) == bytes([0, 7, 8, 9])
    sunday_night = datetime.datetime(2026, 1, 11, 23, 59, 58)  # a Sunday
    assert core.time_bytes(sunday_night) == bytes([6, 23, 59, 58])


# ----------------------------------------------------------- advertisements --


def advert(manufacturer_data=None, local_name=None, service_uuids=None):
    """A stand-in for the advertisement object the Bluetooth library hands over."""
    return SimpleNamespace(
        manufacturer_data=manufacturer_data or {},
        local_name=local_name,
        service_uuids=service_uuids,
    )


def password_block(password=b"1234", device_type=7):
    """Twelve bytes laid out as the lantern does: password[i] = d[8+i] ^ d[2+i]."""
    d = bytearray(12)
    d[2:6] = bytes([0x10, 0x20, 0x30, 0x40])
    d[6] = device_type
    for i, ch in enumerate(password):
        d[8 + i] = ch ^ d[2 + i]
    return bytes(d)


def test_decode_adv_reads_the_password_and_type():
    adv = advert({core.MFG_PASSWORD: password_block(b"1234", 7)})
    assert core.decode_adv(adv) == {"password": "1234", "type": 7}


def test_decode_adv_reads_the_name_and_strips_padding():
    adv = advert({core.MFG_NAME: b"Porch\x00\x00"})
    assert core.decode_adv(adv) == {"name": "Porch"}


def test_decode_adv_ignores_a_password_block_of_the_wrong_size():
    adv = advert({core.MFG_PASSWORD: b"\x00" * 11})
    assert core.decode_adv(adv) == {}


def test_decode_adv_of_an_empty_advertisement_is_empty():
    assert core.decode_adv(advert()) == {}


def test_is_sklight_by_name_service_or_manufacturer_data():
    assert core.is_sklight(advert(local_name="SKLight"))
    assert core.is_sklight(advert(service_uuids=[core.SVC_ADV]))
    assert core.is_sklight(advert({core.MFG_PASSWORD: b""}))


def test_is_sklight_refuses_other_devices():
    assert not core.is_sklight(advert(local_name="Headphones", service_uuids=["0000180f-0000-1000-8000-00805f9b34fb"]))
    assert not core.is_sklight(advert())


# ------------------------------------------------------------ state reports --


@pytest.mark.parametrize(
    "report, text",
    [
        (b"", "?"),
        (None, "?"),
        (bytes([0x01, 1, 2, 3]), "rgb(1,2,3)"),
        (bytes([0x02, 200]), "white 200"),
        (bytes([0x03, 1]), "ON"),
        (bytes([0x03, 0]), "OFF"),
        (bytes([0x04, 6]), "scene 6 Spectrum"),
        (bytes([0x04, 9]), "scene 9 Christmas"),
        (bytes([0x04, 0]), "scene 0 ?"),
        (bytes([0x04, 10]), "scene 10 ?"),
    ],
)
def test_describe_a_state_report(report, text):
    assert core.describe(report) == text


def test_describe_shows_a_truncated_or_unknown_report_as_hex():
    assert core.describe(bytes([0x01, 1])) == "0101"
    assert core.describe(bytes([0x7F, 0xAB])) == "7fab"


# ------------------------------------------------- command allow-list (safety) --


def test_packet_from_command_builds_each_allowed_kind():
    assert core.packet_from_command({"kind": "rgb", "r": 1, "g": 2, "b": 3}) == core.pkt_rgb(1, 2, 3)
    assert core.packet_from_command({"kind": "white", "w": 120}) == core.pkt_white(120)
    assert core.packet_from_command({"kind": "scene", "n": 4}) == core.pkt_scene(4)
    assert core.packet_from_command({"kind": "power", "on": True}) == core.pkt_power(True)


def test_packet_from_command_power_defaults_to_off():
    assert core.packet_from_command({"kind": "power"}) == core.pkt_power(False)


def test_packet_from_command_clamps_values():
    assert core.packet_from_command({"kind": "white", "w": 1}) == core.pkt_white(86)
    assert core.packet_from_command({"kind": "scene", "n": 50}) == core.pkt_scene(9)


def test_packet_from_command_accepts_numbers_sent_as_text():
    assert core.packet_from_command({"kind": "white", "w": "150"}) == core.pkt_white(150)


@pytest.mark.parametrize("cmd", [{}, {"kind": None}, {"kind": "reboot"}, {"kind": "RGB"}, {"kind": "firmware", "n": 1}])
def test_packet_from_command_refuses_any_other_kind(cmd):
    with pytest.raises(ValueError):
        core.packet_from_command(cmd)


def test_packet_from_command_refuses_a_missing_value():
    with pytest.raises(KeyError):
        core.packet_from_command({"kind": "rgb", "r": 1, "g": 2})


def test_every_packet_the_allow_list_can_build_is_seven_bytes_with_a_known_command():
    cmds = [
        {"kind": "rgb", "r": 999, "g": -5, "b": 7},
        {"kind": "white", "w": 10**6},
        {"kind": "scene", "n": -(10**6)},
        {"kind": "power", "on": 1},
    ]
    for cmd in cmds:
        packet = core.packet_from_command(cmd)
        assert len(packet) == 7
        assert packet[0] == 0xFA
        assert packet[1] in (core.CMD_RGB, core.CMD_WHITE, core.CMD_POWER, core.CMD_SCENE)
