#!/usr/bin/env python3
"""
sklight_agent.py - bridge a radio that is near the lanterns to a web server
that is not.

The agent runs on any Windows or Linux machine with Bluetooth within ~10 ft
of the lanterns (a laptop, a Raspberry Pi Zero 2 W on a porch outlet ...).
It long-polls a server for commands, executes them over BLE, and reports
lantern state back. Phones and remote browsers talk to the server; the
server talks to this agent. See docs/agent-protocol.md for the two endpoints
a server has to implement.

    python sklight_agent.py --server https://lights.example.com --key YOUR_AGENT_KEY
    python sklight_agent.py --server ... --key-file agent.key --name porch

Or put SKLIGHT_SERVER / SKLIGHT_KEY in the environment.
"""

import argparse
import asyncio
import json
import logging
import os
import platform
import socket
import sys
import urllib.error
import urllib.request
from pathlib import Path

import sklight_core as core

BASE = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent


def http(method, url, key, body=None, timeout=30):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "User-Agent": f"sklight-agent/{core.VERSION}",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


class Agent:
    def __init__(self, server, key, name, scan_every):
        self.server = server.rstrip("/")
        self.key = key
        self.name = name
        self.scan_every = scan_every
        self.results = []
        self.fleet = core.Fleet(on_note=self._note, on_result=self._result, on_new=lambda l: None)
        self.dirty = asyncio.Event()

    def _note(self, msg, ok):
        pass  # already logged by the core

    def _result(self, lantern, command_id, ok, superseded=False):
        if command_id is None:
            return
        self.results.append(
            {
                "id": command_id,
                "mac": lantern.mac,
                "ok": bool(ok),
                "superseded": superseded,
                "state": lantern.state,
                "error": None if ok else lantern.error,
            }
        )
        self.dirty.set()

    async def poll_loop(self):
        loop = asyncio.get_running_loop()
        backoff = 2
        while True:
            try:
                resp = await loop.run_in_executor(
                    None, lambda: http("GET", f"{self.server}/api/agent/poll?wait=25", self.key, timeout=40)
                )
                backoff = 2
                for cmd in resp.get("commands", []):
                    try:
                        packet = core.packet_from_command(cmd)
                    except Exception as e:  # noqa: BLE001
                        self.results.append(
                            {"id": cmd.get("id"), "mac": None, "ok": False, "error": f"bad command: {e}"}
                        )
                        self.dirty.set()
                        continue
                    queued, skipped = self.fleet.apply(cmd.get("targets", "all"), packet, cmd.get("id"))
                    logging.info("cmd %s %s -> queued %s skipped %s", cmd.get("id"), cmd.get("kind"), queued, skipped)
                    if not queued and not skipped:
                        self.results.append(
                            {"id": cmd.get("id"), "mac": None, "ok": False, "error": "no lantern in range"}
                        )
                        self.dirty.set()
                if resp.get("scan"):
                    asyncio.create_task(self.fleet.scan(6))
            except urllib.error.HTTPError as e:
                logging.error("poll HTTP %s: %s", e.code, e.reason)
                if e.code in (401, 403):
                    logging.error("agent key rejected by the server - check --key")
                    await asyncio.sleep(30)
                else:
                    await asyncio.sleep(backoff)
                    backoff = min(backoff * 2, 60)
            except Exception as e:  # noqa: BLE001
                logging.warning("poll failed: %s", e)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)

    async def report_loop(self):
        loop = asyncio.get_running_loop()
        while True:
            try:
                await asyncio.wait_for(self.dirty.wait(), timeout=3)
            except asyncio.TimeoutError:
                pass  # no change within 3 s: report anyway, this is the normal heartbeat
            self.dirty.clear()
            results, self.results = self.results, []
            body = {
                "agent": {
                    "name": self.name,
                    "version": core.VERSION,
                    "platform": platform.platform(),
                    "scanning": self.fleet.scanning,
                },
                "lanterns": self.fleet.snapshot(),
                "results": results,
            }
            try:
                await loop.run_in_executor(
                    None, lambda: http("POST", f"{self.server}/api/agent/report", self.key, body, timeout=15)
                )
            except Exception as e:  # noqa: BLE001
                logging.warning("report failed: %s", e)
                self.results = results + self.results  # try again next round

    async def scan_loop(self):
        while True:
            await asyncio.sleep(self.scan_every)
            if not any(l.busy for l in self.fleet.lanterns.values()):
                await self.fleet.scan(6)

    async def run(self):
        await self.fleet.start(8)
        await asyncio.gather(self.poll_loop(), self.report_loop(), self.scan_loop())


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--server", default=os.environ.get("SKLIGHT_SERVER"), help="base URL of the lights server")
    ap.add_argument("--key", default=os.environ.get("SKLIGHT_KEY"), help="agent key issued by the server")
    ap.add_argument("--key-file", help="file holding the agent key (one line)")
    ap.add_argument("--name", default=socket.gethostname(), help="how this radio shows up on the server")
    ap.add_argument("--scan-every", type=int, default=120, help="seconds between background rescans")
    ap.add_argument("--log", default=str(BASE / "sklight-agent.log"))
    a = ap.parse_args()
    key = a.key or (Path(a.key_file).read_text().strip() if a.key_file else None)
    if not key and (BASE / "agent.key").exists():  # key file dropped next to the program
        key = (BASE / "agent.key").read_text().strip()
    if not a.server and (BASE / "agent.server").exists():
        a.server = (BASE / "agent.server").read_text().strip()
    if not a.server or not key:
        ap.error("--server and --key are required (or put agent.server / agent.key files next to the program)")
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[logging.FileHandler(a.log, encoding="utf-8"), logging.StreamHandler(sys.stdout)],
    )
    logging.info("sklight agent %s -> %s as %r", core.VERSION, a.server, a.name)
    try:
        asyncio.run(Agent(a.server, key, a.name, a.scan_every).run())
    except KeyboardInterrupt:
        pass  # Ctrl-C is the normal way to stop the agent


if __name__ == "__main__":
    main()
