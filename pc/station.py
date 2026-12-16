"""One loopback dashboard session. Only hello, heartbeat and stop go to UART."""
import csv
import json
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

import serial
from serial.tools import list_ports

from model import Simulator, digest, validate

ADC = ("control_mv", "shunt1_mv", "overc_mv", "combined_mv", "flt_tor_mv",
       "ts1_mv", "ts2_mv", "ts3_mv", "ts4_mv")
PHYSICAL = ("voltage_v", "requested_a", "current_a", "peak_a", "power_w", "capacity_mah",
            "energy_wh", "cell_c", "switch_c", "min_group_v")
COLUMNS = ("run_id", "device_ms", "elapsed_s", "state", "reason", "step", *PHYSICAL,
           "interlocks_ok", "ina228", "vbus_v", "dac_flt_n", *ADC)
ROOT = Path.home() / "DischargeStation" / "runs"


def ports():
    return [dict(port=p.device, label=f"{p.device} · {p.description}") for p in list_ports.comports()]


def open_port(name):
    if name not in {p["port"] for p in ports()}:
        raise ValueError("Select an available serial port.")
    port = serial.Serial(baudrate=115200, timeout=0, write_timeout=0.25)
    port.port = name
    port.dtr = port.rts = False
    port.open()
    return port


def monitor_frame(frame):
    if (frame.get("state") != "idle" or frame.get("interlocks_ok") is not False
            or frame.get("run_id") != "" or frame.get("reason") != "Monitor only"
            or any(k not in frame or frame[k] is not None for k in PHYSICAL)):
        raise ValueError("Unexpected device state or measurements")
    stamp = frame.get("device_ms")
    if type(stamp) is not int or not 0 <= stamp < 2**53:
        raise ValueError("Invalid device timestamp")
    for key in ADC:
        if key not in frame or (frame[key] is not None and
                                (type(frame[key]) is not int or not 0 <= frame[key] <= 5000)):
            raise ValueError(f"Bad ADC sample ({key})")
    value = frame.get("vbus_v")
    status = frame.get("ina228")
    if (status not in ("unavailable", "bus_error", "read_error", "no_conversion", "unverified")
            or (status == "unverified") != (value is not None)
            or (value is not None and (type(value) not in (int, float) or not 0 <= value <= 103))
            or frame.get("dac_flt_n") not in (0, 1) or frame.get("step") != 0):
        raise ValueError("Invalid sensor report")
    return {k: frame.get(k) for k in COLUMNS}


class Station:
    def __init__(self, root=ROOT, opener=open_port):
        self.lock = threading.RLock()
        self.root, self.opener = root, opener
        self.source = "offline"
        self.reason = "Select the CP2102 port or try an offline simulation."
        self.port = self.sim = self.hello = self.file = self.folder = None
        self.history = deque(maxlen=300)
        self.count = 0
        self.last_poll = time.monotonic()
        self.params = None
        self.token = ""

    def _begin_log(self, run_id, settings):
        folder = self.root / run_id
        folder.mkdir(parents=True)
        meta = dict(source=self.source, device=self.hello, settings=settings,
                    started_utc=datetime.now(timezone.utc).isoformat(), run_id=run_id)
        (folder / "settings.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        self.file = (folder / "samples.csv").open("x", encoding="utf-8", newline="")
        self.writer = csv.DictWriter(self.file, COLUMNS, extrasaction="ignore")
        self.writer.writeheader()
        self.file.flush()
        self.folder = folder
        self.history.clear()
        self.count = 0

    def _close_log(self):
        if self.file:
            file, self.file = self.file, None
            file.close()

    def _record(self, sample):
        if sample is None:
            return
        self.writer.writerow(sample)
        self.file.flush()
        self.count += 1
        self.history.append(sample)
        if sample["state"] in ("complete", "fault"):
            self._close_log()

    def _end(self, reason):
        try:
            if self.sim:
                self._record(self.sim.stop(reason, fault=True))
            if self.port and self.file:
                end = dict(state="disconnected", reason=reason, run_id=self.folder.name,
                           interlocks_ok=False)
                # The last good device time belongs to the last sample, not the host event.
                self.writer.writerow(end)
            if self.port and self.hello:
                try:
                    self.port.write(b'{"op":"stop"}\n')
                except OSError:
                    pass
        finally:
            port, self.port = self.port, None
            self.source, self.reason = "offline", reason
            self.sim = self.hello = self.params = None
            self.history.clear()
            try:
                if port:
                    port.close()
            finally:
                self._close_log()

    def disconnect(self):
        with self.lock:
            self._end("Disconnected. Physical output state unknown.")

    def _hello(self, obj, now):
        if (self.hello or obj.get("protocol") != 1 or obj.get("device") != "Discharge PCB"
                or obj.get("monitor_only") is not True or obj.get("ready") is not False
                or obj.get("modes") != [] or obj.get("channels") != []
                or not all(isinstance(obj.get(k), str) and obj[k] for k in ("firmware", "calibration"))):
            raise ValueError("Expected a protocol 1 monitor-only board")
        self.hello = obj
        self.reason = "Waiting for telemetry"
        self.last_rx = now
        self.next_send = now + 0.4
        self._begin_log(run_name(), {"port": self.port.port, "baud": 115200})

    def _usb_tick(self, now):
        if not self.hello and now - self.last_rx >= 5:
            raise TimeoutError("No compatible handshake")
        if self.hello and now - self.last_rx >= 2:
            raise TimeoutError("Stale telemetry")
        data = self.port.read(8192)
        self.buffer.extend(data)
        while b"\n" in self.buffer:
            line, _, self.buffer = self.buffer.partition(b"\n")
            if len(line) > 2048:
                raise ValueError("Oversized USB frame")
            if not line.startswith(b"{") and not self.hello:
                continue  # ROM boot banner
            obj = json.loads(line.decode("utf-8"))
            if not isinstance(obj, dict):
                raise ValueError("Invalid USB frame")
            if obj.get("type") == "hello":
                self._hello(obj, now)
            elif self.hello:
                if obj.get("type") != "sample":
                    raise ValueError("Unexpected USB response")
                sample = monitor_frame(obj)
                stamp = sample["device_ms"]
                if self.history and stamp <= self.history[-1]["device_ms"]:
                    raise ValueError("Device reset or repeated frame")
                if not self.history:
                    self.base_ms = stamp
                sample.update(run_id=self.folder.name, elapsed_s=(stamp - self.base_ms)/1000)
                self._record(sample)
                self.last_rx = now
                self.reason = "USB monitor only"
        if len(self.buffer) > 2048:
            raise ValueError("Unterminated USB frame")
        if not self.hello and now >= self.next_send:
            self.port.write(b'{"op":"hello","protocol":1}\n')
            self.next_send = now + 1
        elif self.hello and now >= self.next_send:
            self.port.write(b'{"op":"heartbeat"}\n')
            self.next_send = now + 0.4

    def tick(self, now):
        with self.lock:
            try:
                if self.source == "offline":
                    return
                if now - self.last_poll >= 4:
                    self._end("Browser polling lost. Physical output state unknown.")
                elif self.port:
                    self._usb_tick(now)
                elif self.sim.state == "running":
                    if now - self.next_sample >= 2:
                        self._record(self.sim.stop("Simulation stalled", fault=True))
                    while self.sim.state == "running" and now >= self.next_sample:
                        self._record(self.sim.advance())
                        self.next_sample += 0.1
            except (OSError, ValueError, RecursionError, serial.SerialException) as exc:
                self._end(f"{exc}. Link closed. Physical output state unknown.")

    def command(self, data):
        with self.lock:
            op = data.get("op")
            now = time.monotonic()
            if op == "disconnect" or (op == "stop" and self.port):
                self.disconnect()
            elif op == "stop":
                if self.sim:
                    self._record(self.sim.stop())
            elif op in ("demo", "connect"):
                if self.source != "offline":
                    raise ValueError("Disconnect the current session first.")
                if op == "demo":
                    self.source, self.sim = "simulation", Simulator()
                    self.hello = dict(firmware="virtual-cell-1", calibration="synthetic")
                else:
                    self.port = self.opener(data.get("port"))
                    self.source, self.reason = "usb", "Waiting for protocol 1 handshake"
                    self.buffer = bytearray()
                    self.last_rx, self.next_send = now, 0
                self.last_poll = now
                self.history.clear()
            elif not self.sim:
                raise ValueError("Physical operation is locked. Use simulation for test plans.")
            elif op == "prepare":
                cfg = validate(data.get("settings"))
                payload = json.dumps(cfg, sort_keys=True, separators=(",", ":"), allow_nan=False)
                run_id, checksum = run_name(), digest(payload)
                self.sim.prepare(payload, checksum, run_id)
                self.params = cfg
                self.token = uuid.uuid4().hex
                try:
                    self._begin_log(run_id, dict(plan=cfg, payload=payload, sha256=checksum))
                except OSError:
                    self._end("Could not open log")
                    raise
            elif op == "start":
                if data.get("token") != self.token or not self.token:
                    raise ValueError("The plan changed. Arm again.")
                self._record(self.sim.start(self.sim.last_run, self.sim.checksum))
                self.next_sample = now + 0.1
            elif op == "clear" and self.sim.state == "fault":
                self.sim = Simulator()
                self.history.clear()
                self.params = None
            else:
                raise ValueError("Command unavailable in the current state.")

    def status(self, after=0, run=""):
        with self.lock:
            self.last_poll = time.monotonic()
            name = self.folder.name if self.folder else ""
            samples = list(self.history)
            if name == run and 0 <= after <= self.count:
                samples = samples[-(self.count-after):] if self.count > after else []
            state = "offline"
            if self.sim:
                state = self.sim.state
            elif self.port:
                state = "monitor" if self.history else "connecting"
            return dict(source=self.source, state=state, device=self.hello,
                        reason=self.sim.reason if self.sim else self.reason,
                        token=self.token if state == "armed" else "",
                        settings=self.params, samples=samples, run=name, count=self.count)


def run_name():
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:12]
