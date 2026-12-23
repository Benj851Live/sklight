"""Tests for the lantern session logic in sklight_core, run against a stand-in for the
Bluetooth library: who is addressed, "latest command wins", and the retry-once rule.

Nothing here opens a radio or a network connection.
"""

import asyncio

import pytest

import sklight_core as core

MAC_ONE = "AA:BB:CC:DD:EE:01"
MAC_TWO = "AA:BB:CC:DD:EE:02"
PACKET = core.pkt_power(True)


class FakeServices:
    def get_characteristic(self, _char):
        return type("Characteristic", (), {"properties": ["write"]})()


class FakeClient:
    """Stands in for BleakClient: records writes, can be told to fail them."""

    def __init__(self, fail_writes=0):
        self.is_connected = True
        self.services = FakeServices()
        self.fail_writes = fail_writes
        self.writes = []
        self.disconnects = 0

    async def write_gatt_char(self, char, data, response=False):
        if self.fail_writes:
            self.fail_writes -= 1
            raise RuntimeError("link lost")
        self.writes.append((char, bytes(data), response))

    async def disconnect(self):
        self.disconnects += 1
        self.is_connected = False


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    """The session code sleeps between steps; make those sleeps instant."""
    real_sleep = asyncio.sleep

    async def instant(_seconds):
        await real_sleep(0)

    monkeypatch.setattr(core.asyncio, "sleep", instant)


def connected_lantern(client):
    lantern = core.Lantern(MAC_ONE)
    lantern.client = client
    lantern.connected = True
    return lantern


# ------------------------------------------------------------------- send --


def test_send_writes_the_packet_on_an_open_session():
    client = FakeClient()
    lantern = connected_lantern(client)

    assert asyncio.run(lantern.send(PACKET)) is True

    assert client.writes == [(core.CHAR_CMD, PACKET, True)]
    assert lantern.error is None
    assert lantern.fails == 0
    assert lantern.busy is False


def test_send_reconnects_once_after_a_failed_write_and_then_succeeds():
    broken = FakeClient(fail_writes=1)
    fresh = FakeClient()
    lantern = connected_lantern(broken)

    async def reconnect():
        lantern.client = fresh
        lantern.connected = True

    lantern.connect = reconnect

    assert asyncio.run(lantern.send(PACKET)) is True

    assert broken.disconnects == 1
    assert fresh.writes == [(core.CHAR_CMD, PACKET, True)]
    assert lantern.fails == 0
    assert lantern.error is None


def test_send_gives_up_after_two_attempts_and_remembers_why():
    lantern = connected_lantern(FakeClient(fail_writes=5))

    async def reconnect_to_another_broken_link():
        lantern.client = FakeClient(fail_writes=5)
        lantern.connected = True

    lantern.connect = reconnect_to_another_broken_link

    assert asyncio.run(lantern.send(PACKET)) is False

    assert lantern.fails == 1
    assert lantern.error == "link lost"
    assert lantern.busy is False
    assert lantern.connected is False


def test_send_to_a_lantern_never_seen_fails_with_a_plain_reason():
    lantern = core.Lantern(MAC_ONE)

    assert asyncio.run(lantern.send(PACKET)) is False

    assert "not in range" in lantern.error


# ------------------------------------------------------------ queue / fleet --


def test_a_newer_command_replaces_one_not_yet_sent():
    seen = []
    fleet = core.Fleet(
        known=[MAC_ONE], on_result=lambda lantern, cid, ok, superseded: seen.append((cid, ok, superseded))
    )
    lantern = fleet.lanterns[MAC_ONE]

    lantern.queue(core.pkt_power(True), command_id="first")
    lantern.queue(core.pkt_power(False), command_id="second")

    assert seen == [("first", None, True)]
    assert lantern.pending == ("second", core.pkt_power(False))


def test_resolve_all_means_only_lanterns_in_range():
    fleet = core.Fleet(known=[MAC_ONE, MAC_TWO])
    near = fleet.lanterns[MAC_ONE]
    near.ble_device = object()
    near.last_seen = core.time.time()

    assert fleet.resolve("all") == [near]
    assert fleet.resolve(None) == [near]


def test_resolve_by_address_ignores_case_and_unknown_addresses():
    fleet = core.Fleet(known=[MAC_ONE, MAC_TWO])

    found = fleet.resolve([MAC_TWO.lower(), "11:22:33:44:55:66"])

    assert [lantern.mac for lantern in found] == [MAC_TWO]


def test_apply_queues_for_a_lantern_that_was_heard_and_skips_one_that_was_not():
    results = []
    fleet = core.Fleet(
        known=[MAC_ONE, MAC_TWO], on_result=lambda lantern, cid, ok, superseded: results.append((lantern.mac, cid, ok))
    )
    fleet.lanterns[MAC_ONE].ble_device = object()

    queued, skipped = fleet.apply([MAC_ONE, MAC_TWO], PACKET, command_id=7)

    assert queued == [MAC_ONE]
    assert skipped == [MAC_TWO]
    assert fleet.lanterns[MAC_ONE].pending == (7, PACKET)
    assert fleet.lanterns[MAC_TWO].pending is None
    assert results == [(MAC_TWO, 7, False)]


def test_fleet_snapshot_is_sorted_by_address():
    fleet = core.Fleet(known=[MAC_TWO, MAC_ONE])

    assert [row["mac"] for row in fleet.snapshot()] == [MAC_ONE, MAC_TWO]
