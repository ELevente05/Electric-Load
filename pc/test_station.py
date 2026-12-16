import csv
import io
import json
import tempfile
import time
import unittest
from pathlib import Path

from openpyxl import Workbook

from model import Simulator, digest, profile_stats, validate, workbook
from station import ADC, PHYSICAL, Station

BASE = dict(mode="CC", current_a=2, duration_s=60, cutoff_v=3, capacity_mah=500)


def prepare(sim, **overrides):
    payload = json.dumps(BASE | overrides)
    checksum = digest(payload)
    sim.prepare(payload, checksum, "run")
    return checksum


def running(**overrides):
    sim = Simulator()
    sim.start("run", prepare(sim, **overrides))
    return sim


class ModelTest(unittest.TestCase):
    def test_cc_energy_and_time(self):
        sim = running(duration_s=1)
        for _ in range(10):
            sim.advance()
        self.assertEqual(sim.reason, "Time cutoff")
        self.assertAlmostEqual(sim.mah, 2/3.6)
        self.assertAlmostEqual(sim.wh, 4.11*2/3600, places=6)
        self.assertEqual(sim.last["requested_a"], 0)

    def test_voltage_and_capacity(self):
        self.assertEqual(running(cutoff_v=4.15).reason, "Voltage cutoff")
        sim = running(capacity_mah=.1)
        sim.advance()
        self.assertEqual(sim.advance()["reason"], "Capacity cutoff")

    def test_power(self):
        sim = running(mode="CP", power_w=12)
        for _ in range(20):
            self.assertAlmostEqual(sim.advance()["power_w"], 12)

    def test_taper(self):
        sim = running(mode="CV", target_v=4.199, taper_a=.1, hold_s=.3)
        self.assertAlmostEqual(sim.last["voltage_v"], 4.199)
        sim.advance()
        self.assertEqual(sim.advance()["state"], "running")
        self.assertEqual(sim.advance()["reason"], "Taper complete")
        with self.assertRaises(ValueError):
            running(mode="CV", target_v=3, taper_a=.1, hold_s=.3)

    def test_profile_boundaries(self):
        sim = running(mode="Profile", steps=[[1,.1],[0,.2],[7,.1]])
        self.assertEqual(sim.last["current_a"], 1)
        self.assertEqual(sim.advance()["step"], 2)
        self.assertEqual(sim.advance()["current_a"], 0)
        self.assertEqual(sim.advance()["peak_a"], 7)
        self.assertEqual(sim.advance()["reason"], "Profile complete")
        self.assertAlmostEqual(sim.mah, .8/3.6)
        self.assertEqual(sim.last["elapsed_s"], .4)

    def test_workbook(self):
        profile = workbook(Path(__file__).with_name("example.xlsx").read_bytes())
        self.assertEqual(profile["duration_s"], 15)
        self.assertEqual(profile["peak_a"], 7)
        for row in [("bad", 1), (1, 2, 3), ("=1+1", 1)]:
            book = Workbook()
            book.active.append(("current_A", "duration_s"))
            book.active.append(row)
            buf = io.BytesIO()
            book.save(buf)
            with self.assertRaises(ValueError):
                workbook(buf.getvalue())
        with self.assertRaises(ValueError):
            workbook(b"not a workbook")

    def test_pulse_and_ranges(self):
        profile_stats([[6, 2], [7, 1], [0, .1], [8, 3]])
        for steps in ([[6,2],[8,1.1]], [[0,0]], [[4,.15]], [[11,.1]],
                      [[1,1]]*1001, [[False,1]], [[-1,2]], [[float("nan"),1]]):
            with self.assertRaises(ValueError):
                profile_stats(steps)
        for cfg in [dict(current_a=6), dict(duration_s=0), dict(cutoff_v=0),
                    dict(capacity_mah=None), dict(mode="CP",power_w=15)]:
            with self.assertRaises(ValueError):
                validate(BASE | cfg)

    def test_replay_checksum_and_stop(self):
        sim = Simulator()
        with self.assertRaises(ValueError):
            sim.prepare(json.dumps(BASE), "bad", "run")
        checksum = prepare(sim)
        for key in [("other",checksum), ("run","wrong")]:
            with self.assertRaises(ValueError):
                sim.start(*key)
        sim.start("run", checksum)
        with self.assertRaises(ValueError):
            sim.start("run", checksum)
        sim.stop()
        self.assertIsNone(sim.stop())
        with self.assertRaises(ValueError):
            prepare(sim)


class FakePort:
    port = "virtual"

    def __init__(self):
        self.sent = []
        self.pending = b""
        self.closed = False

    def write(self, data):
        self.sent.append(json.loads(data)["op"])

    def read(self, size):
        data, self.pending = self.pending[:size], self.pending[size:]
        return data

    def close(self):
        self.closed = True

    def queue(self, frame):
        self.pending += json.dumps(frame).encode()+b"\n"


HELLO = dict(type="hello", protocol=1, device="Discharge PCB", monitor_only=True,
             ready=False, firmware="dev", calibration="pending", modes=[], channels=[])
SAMPLE = dict.fromkeys(ADC+PHYSICAL) | dict(type="sample", state="idle", run_id="", step=0,
    interlocks_ok=False, reason="Monitor only", device_ms=1000, ina228="unavailable", dac_flt_n=1)


class StationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.port = FakePort()
        self.station = Station(Path(self.tmp.name), lambda name:self.port)
        self.addCleanup(self.station.disconnect)

    def connect(self, hello=HELLO):
        self.station.command(dict(op="connect"))
        self.now = time.monotonic()
        self.station.tick(self.now)
        self.port.pending = b"ESP-ROM\r\n"
        self.port.queue(hello)
        self.station.tick(self.now+.1)

    def test_monitor_heartbeat_nulls_and_stop(self):
        self.connect()
        with self.assertRaises(ValueError):
            self.station.command(dict(op="prepare", settings=BASE))
        self.port.queue(SAMPLE)
        self.port.queue(SAMPLE | {"device_ms":1125})
        self.station.tick(self.now+1)
        self.assertEqual(self.station.history[-1]["elapsed_s"], .125)
        self.station.command(dict(op="stop"))
        self.station.command(dict(op="stop"))
        self.assertEqual(self.port.sent, ["hello","heartbeat","stop"])
        with (self.station.folder/"samples.csv").open() as f:
            rows = list(csv.DictReader(f))
            self.assertEqual(rows[0]["current_a"], "")
            self.assertEqual(rows[-1]["state"], "disconnected")

    def test_bad_handshake(self):
        self.connect(HELLO | {"ready":True})
        self.assertTrue(self.port.closed)
        self.assertIsNone(self.station.folder)

    def test_stale(self):
        self.connect()
        self.station.tick(self.now+2.2)
        self.assertTrue(self.port.closed)
        self.assertIn("unknown",self.station.reason)

    def test_reconnect_after_reset(self):
        self.connect()
        self.port.queue(SAMPLE)
        self.port.queue(SAMPLE | {"device_ms":1})
        self.station.tick(self.now+.2)
        self.assertTrue(self.port.closed)
        self.assertFalse(self.station.history)
        first = self.station.folder
        self.port = FakePort()
        self.connect()
        self.assertNotEqual(first, self.station.folder)
        self.assertEqual(self.station.status()["state"], "connecting")

    def test_unexpected_measurement(self):
        self.connect()
        self.port.queue(SAMPLE | {"voltage_v":4.2})
        self.station.tick(self.now+.2)
        self.assertTrue(self.port.closed)

    def test_no_browser(self):
        self.connect()
        self.station.tick(self.now+4.1)
        self.assertTrue(self.port.closed)
        self.assertIn("polling lost",self.station.reason)

    def test_run_and_latched_fault(self):
        s = self.station
        s.command(dict(op="demo"))
        s.command(dict(op="prepare",settings=BASE))
        with self.assertRaises(ValueError):
            s.command(dict(op="start",token="wrong"))
        s.command(dict(op="start",token=s.token))
        s.tick(s.next_sample+2.1)
        self.assertEqual(s.sim.state, "fault")
        with self.assertRaises(ValueError):
            s.command(dict(op="prepare",settings=BASE))
        s.command(dict(op="clear"))
        self.assertEqual(s.sim.state, "idle")
        settings=json.loads((s.folder/"settings.json").read_text())["settings"]
        self.assertEqual(settings["sha256"], digest(settings["payload"]))
