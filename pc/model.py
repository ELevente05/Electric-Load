"""Offline-only single-cell emulator and workbook validation. No serial I/O."""
import hashlib
import io
import json
import math
import zipfile

from openpyxl import load_workbook

# Deliberate simulation parameters, never sent to the board.
CONTINUOUS_A, PEAK_A, PULSE_TICKS = 5, 10, 30
HZ = 10
MODES = ("CC", "CP", "CV", "Profile")


def number(value, label, low, high):
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError(f"{label} must be a number from {low} to {high}.")
    return value


def ticks(value, label):
    n = number(value, label, 0.1, 86400) * HZ
    if abs(n - round(n)) > 1e-8:
        raise ValueError(f"{label} must use 0.1 s increments.")
    return round(n)


def profile_stats(steps):
    if not isinstance(steps, list) or not 1 <= len(steps) <= 1000:
        raise ValueError("Provide 1 to 1,000 profile steps.")
    total = pulse = 0
    peak = charge = 0.0
    for i, row in enumerate(steps, 2):
        if not isinstance(row, (list, tuple)) or len(row) != 2:
            raise ValueError(f"Row {i} must have exactly two cells.")
        a = number(row[0], f"Row {i} current (A)", 0, PEAK_A)
        n = ticks(row[1], f"Row {i} duration (s)")
        total += n
        peak = max(peak, a)
        charge += a * n / (HZ * 3.6)
        pulse = pulse + n if a > CONTINUOUS_A else 0
        if pulse > PULSE_TICKS:
            raise ValueError(f"Row {i} exceeds 3 consecutive seconds above 5 A.")
    if total > 86400 * HZ:
        raise ValueError("Profile exceeds 24 hours.")
    return dict(duration_s=total / HZ, peak_a=peak, mah=charge, steps=steps)


def workbook(data):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if sum(item.file_size for item in archive.infolist()) > 10_000_000:
                raise ValueError("Workbook too large.")
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=False, keep_links=False)
        try:
            sheet = book.active
            sheet.reset_dimensions()
            rows = sheet.iter_rows(values_only=True)
            if next(rows, ()) != ("current_A", "duration_s"):
                raise ValueError("Expected exactly current_A and duration_s on the active sheet.")
            steps = []
            for row in rows:
                if len(steps) >= 1000:
                    raise ValueError("At most 1,000 steps.")
                steps.append(row)
        finally:
            book.close()
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("Cannot read this .xlsx file.") from exc
    return profile_stats(steps)


def validate(cfg):
    if not isinstance(cfg, dict) or cfg.get("mode") not in MODES:
        raise ValueError("Select CC, CP, CV or Profile.")
    mode = cfg["mode"]
    low = number(cfg.get("cutoff_v"), "Minimum voltage", 2.5, 4.19)
    number(cfg.get("capacity_mah"), "Capacity (mAh)", 0.01, 2600)
    ticks(cfg.get("duration_s"), "Time limit")
    if mode == "Profile":
        profile_stats(cfg.get("steps"))
    elif mode == "CP":
        number(cfg.get("power_w"), "Power (W)", 0.01, 12.5)
    else:
        limit = number(cfg.get("current_a"), "Current (A)", 0.001, CONTINUOUS_A)
        if mode == "CV":
            if number(cfg.get("target_v"), "CV target", 2.5, 4.2) <= low:
                raise ValueError("CV target must exceed the minimum voltage.")
            if number(cfg.get("taper_a"), "Taper (A)", 0.001, limit) >= limit:
                raise ValueError("Taper must be below the current limit.")
            ticks(cfg.get("hold_s"), "Taper hold")
    return cfg


def digest(payload):
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class Simulator:
    """Fixed 100 ms sample intervals. Each sample describes the next interval."""
    def __init__(self):
        self.state = "idle"
        self.last_run = ""
        self.last = None
        self.reason = "Simulation ready"

    def prepare(self, payload, checksum, run_id):
        if self.state not in ("idle", "complete") or not run_id or run_id == self.last_run:
            raise ValueError("Cannot prepare this run.")
        if digest(payload) != checksum:
            raise ValueError("Settings checksum mismatch.")
        self.cfg = validate(json.loads(payload))
        self.checksum = checksum
        self.last_run = run_id
        self.state, self.reason = "armed", "Simulation armed"
        self.last = None
        self.n = self.index = self.held = 0
        self.mah = self.wh = self.peak = 0.0
        if self.cfg["mode"] == "Profile":
            self.boundary = ticks(self.cfg["steps"][0][1], "Duration")

    def start(self, run_id, checksum):
        if self.state != "armed" or (run_id, checksum) != (self.last_run, self.checksum):
            raise ValueError("Start requires the matching armed run.")
        self.state, self.reason = "running", ""
        return self._sample()

    def _demand(self, ocv, resistance):
        c = self.cfg
        if c["mode"] == "CC":
            return c["current_a"]
        if c["mode"] == "CP":
            # Solve P = I * (open-circuit voltage - I * internal resistance).
            p = c["power_w"]
            return 2 * p / (ocv + math.sqrt(ocv**2 - 4 * resistance * p))
        if c["mode"] == "CV":
            return min(c["current_a"], max(0, (ocv - c["target_v"]) / resistance))
        return c["steps"][self.index][0]

    def _sample(self):
        ocv, resistance = 4.2 - 1.7 * self.mah / 2600, 0.045
        a = self._demand(ocv, resistance)
        v = ocv - resistance * a
        self.peak = max(self.peak, a)
        self.last = dict(type="sample", state=self.state, run_id=self.last_run,
                         device_ms=self.n * 100, elapsed_s=self.n / HZ, reason="",
                         voltage_v=v, current_a=a, requested_a=a, peak_a=self.peak,
                         power_w=v*a, capacity_mah=self.mah, energy_wh=self.wh,
                         cell_c=24 + 0.025*a*a, switch_c=25 + 0.22*a*a,
                         step=self.index + 1, min_group_v=v, interlocks_ok=True)
        if v <= self.cfg["cutoff_v"]:
            return self.stop("Voltage cutoff")
        return self.last

    def advance(self):
        if self.state != "running":
            raise ValueError("Simulation is not running.")
        c, prev = self.cfg, self.last
        self.mah += prev["current_a"] / (3.6 * HZ)
        self.wh += prev["power_w"] / (3600 * HZ)
        self.n += 1
        if self.mah >= c["capacity_mah"]:
            return self.stop("Capacity cutoff")
        if self.n >= ticks(c["duration_s"], "Time"):
            return self.stop("Time cutoff")
        if c["mode"] == "Profile" and self.n == self.boundary:
            if self.index + 1 == len(c["steps"]):
                return self.stop("Profile complete")
            self.index += 1
            self.boundary += ticks(c["steps"][self.index][1], "Duration")
        if c["mode"] == "CV":
            self.held = self.held + 1 if prev["current_a"] <= c["taper_a"] else 0
            if self.held >= ticks(c["hold_s"], "Hold"):
                return self.stop("Taper complete")
        return self._sample()

    def stop(self, reason="Operator stop", fault=False):
        if self.state not in ("armed", "running"):
            return None
        self.state, self.reason = ("fault" if fault else "complete"), reason
        self.last = dict(self.last or {}, type="sample", run_id=self.last_run,
                         device_ms=self.n * 100, elapsed_s=self.n / HZ, state=self.state,
                         reason=reason, capacity_mah=self.mah, energy_wh=self.wh,
                         requested_a=0, interlocks_ok=False)
        # Keep the last observed V, I and P as the trip snapshot.
        return self.last
