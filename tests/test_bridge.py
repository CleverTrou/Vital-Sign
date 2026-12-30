"""End to end: run bridge.py with the demo source and read its WebSocket."""

import asyncio
import json
import socket
import sys
import tempfile
import unittest
from pathlib import Path

import websockets

from vitalsign import display

BRIDGE = Path(__file__).resolve().parent.parent / "bridge.py"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("localhost", 0))
        return s.getsockname()[1]


class BridgeTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.port = free_port()
        # Not the real overlay.json, which may hold someone's settings.
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.display_file = Path(self.dir.name) / display.FILENAME
        display.save(self.display_file, display.Display("rings"))
        self.proc = await asyncio.create_subprocess_exec(
            sys.executable, str(BRIDGE), "--source", "demo", "--ws-port", str(self.port),
            "--display-file", str(self.display_file),
            stderr=asyncio.subprocess.DEVNULL,
        )

    async def asyncTearDown(self):
        self.proc.terminate()
        await self.proc.wait()

    async def connect(self, **kwargs):
        async with asyncio.timeout(10):
            while True:
                try:
                    return await websockets.connect(f"ws://localhost:{self.port}", **kwargs)
                except OSError:
                    await asyncio.sleep(0.1)

    async def test_demo_readings_reach_the_overlay_socket(self):
        ws = await self.connect()
        async with asyncio.timeout(5):
            messages = [json.loads(await ws.recv()) for _ in range(4)]
        await ws.close()
        readings = [m for m in messages if m["type"] == "reading"]
        self.assertTrue(readings)
        r = readings[-1]
        self.assertEqual(r["source"], "Demo")
        self.assertTrue(40 <= r["hr"] <= 140 and 85 <= r["spo2"] <= 100)
        for key in ("worn", "calibrating", "battery", "movement", "pi", "ts", "hr_source", "spo2_source", "zone"):
            self.assertIn(key, r)

    async def test_overlay_settings_arrive_first_and_again_when_they_change(self):
        ws = await self.connect()

        async def next_display():
            async with asyncio.timeout(5):
                while (m := json.loads(await ws.recv()))["type"] != "display":
                    pass
            return m

        async with asyncio.timeout(5):
            first = json.loads(await ws.recv())
        self.assertEqual(first, {"type": "display", **display.Display("rings").as_dict()})
        self.display_file.write_text('{"style": "fancy"}')  # ignored: the overlay keeps its look
        await asyncio.sleep(0.8)
        display.save(self.display_file, display.Display("bar", max_hr=100))
        changed = await next_display()
        self.assertEqual((changed["style"], changed["max_hr"]), ("bar", 100))
        async with asyncio.timeout(5):
            while (m := json.loads(await ws.recv()))["type"] != "reading":
                pass
        self.assertGreaterEqual(m["zone"], 2)  # the demo's 70-odd bpm, against the new maximum
        self.display_file.unlink()
        self.assertEqual((await next_display())["style"], display.DEFAULT_STYLE)
        await ws.close()

    async def test_foreign_web_origin_is_refused(self):
        with self.assertRaises(websockets.InvalidStatus):
            await self.connect(origin="https://example.com")

    async def test_bad_source_is_a_usage_error(self):
        proc = await asyncio.create_subprocess_exec(
            sys.executable, str(BRIDGE), "--source", "pulsoid", stderr=asyncio.subprocess.PIPE
        )
        _, err = await proc.communicate()
        self.assertEqual(proc.returncode, 2)
        self.assertIn(b"unknown source 'pulsoid'", err)


if __name__ == "__main__":
    unittest.main()
