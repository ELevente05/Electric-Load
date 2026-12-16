"""Linux PTY integration test using the real firmware with stubbed GPIO/I2C."""
import csv
import json
import os
import pty
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import serial

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pc"))
from station import Station


def run(binary, folder, sensor):
    master, slave = pty.openpty()
    port = serial.Serial(os.ttyname(slave), 115200, timeout=1)
    env = dict(os.environ)
    env.pop("FAKE_INA", None)
    if sensor:
        env["FAKE_INA"] = "1"
    proc = subprocess.Popen([binary], stdin=master, stdout=master, env=env)
    try:
        # Exercise framing, rejected control and idempotent STOP even before hello.
        for line, expected in [(b"{" , "error"), (b"x"*300, "error"),
                               (b'{"op":"hello","protocol":2}', "error"),
                               (b'{"op":"prepare"}', "error"), (b'{"op":"start"}', "error"),
                               (b'{"op":"stop"}', "ack"), (b'{"op":"stop"}', "ack")]:
            port.write(line+b"\n")
            while True:
                answer = json.loads(port.readline())
                if answer["type"] != "sample":
                    break
            assert answer["type"] == expected
        port.timeout = 0
        station = Station(folder, lambda name: port)
        station.command(dict(op="connect"))
        deadline = time.monotonic() + 3
        while station.count < 13 and time.monotonic() < deadline:
            station.tick(time.monotonic())
            time.sleep(.01)
        status = station.status()
        assert status["state"] == "monitor", status["reason"]
        assert status["device"]["ready"] is False
        assert status["count"] >= 13
        s = status["samples"][-1]
        assert s["ts2_mv"] == 1700 and s["ts3_mv"] == 1600
        assert s["voltage_v"] is None and s["current_a"] is None
        assert s["vbus_v"] == (4.0 if sensor else None)
        assert s["ina228"] == ("unverified" if sensor else "unavailable")
        assert 1.15 <= s["elapsed_s"] <= 1.6
        proc.terminate()
        proc.wait()
        station.tick(time.monotonic()+2.1)
        assert station.source == "offline" and not port.is_open and not station.history
        with (station.folder/"samples.csv").open() as f:
            records = list(csv.DictReader(f))
        assert len(records) == station.count + 1 and records[-2]["voltage_v"] == ""
        assert records[-1]["state"] == "disconnected"
        assert json.loads((station.folder/"settings.json").read_text())["device"]["firmware"] == "monitor-1.0"
    finally:
        port.close()
        proc.terminate()
        proc.wait()
        os.close(slave)
        os.close(master)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        run(sys.argv[1], Path(tmp), False)
        run(sys.argv[1], Path(tmp), True)
    print("Both PTY firmware sessions passed")
