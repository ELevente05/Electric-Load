# SZEngine · Electric Load

An ESP32-S3 USB monitor and a local PC discharge dashboard for the **dummyload_mc** board.
The dashboard styling and SZEngine mark come from the [Logger viewer](https://github.com/ELevente05/Logger/tree/75353f78469acd03b56a116f0cd0e07c13252234/viewer).

**This version cannot start a physical discharge.** USB sessions log diagnostics only.
CC, CP, CV and dynamic tests run against an isolated virtual cell. No battery, driver
or load should be connected during controller bring-up. Ending monitoring does not
interrupt a passive load. See [board checks](docs/BOARD.md) before applying power.

![Profile simulation in the PC dashboard](docs/dashboard.png)

## Run the PC app

On Windows with Python 3.10+ and the Python launcher, run **pc/Launch_Windows.bat**.
It creates a virtual environment and installs the PC dependencies. For other platforms
or a manual launch, run the following in a Python environment from the project root.

```sh
python -m pip install -r pc/requirements.txt
python pc/app.py
```

The Python server opens the dashboard on the same PC at 127.0.0.1 port 8173.
Use `--no-browser` or `--port 8174` if needed. Keep the dashboard open and in the
foreground during acquisition. Use a single dashboard tab. Ctrl+C exits the server.

### Try a virtual discharge

1. Choose **Try demo**. Set constant current, constant power, constant voltage with
   taper hold, or a dynamic profile. Enter minimum V, maximum mAh and maximum seconds.
2. For a profile, download the **Example .xlsx** and load it with the file picker.
   The 15 s example includes rests and a short pulse. The active sheet must contain
   exactly `current_A` and `duration_s`, with 1–1,000 numeric rows, no formulas.
   Durations use 0.1 s increments. Zero current means rest. Adjacent steps above 5 A
   count as one pulse, limited to 3 s. Check the preview before arming.
3. Choose **Arm simulation** and then **Start**. Stop manually or let the first cutoff,
   taper hold or profile end terminate the run. The terminal row retains the last
   observed readings and zeros the request. Arm again for another test.

The virtual cell has 2.6 Ah capacity, a linear open-circuit curve and 45 mΩ internal
resistance. Synthetic limits are 5 A continuous, 10 A peak and 12.5 W in CP.
All limits, temperatures and traces in demo mode are illustrative. No demo commands
or limits are transmitted to hardware.

### Monitor a controller

Build the firmware in VS Code with PlatformIO or use `pio run -j 4` from the root.
The existing environment name is retained for compatibility. Its flash and partition
settings target IC2, ESP32-S3-WROOM-1U-N16. After the electrical checks and with
the load disconnected, use the CP2102 serial port for PlatformIO Upload. Close
the PlatformIO serial monitor before opening the same port in the PC app.

Choose **Connect USB → Open monitor**. After a validated handshake the app starts
logging. Check **Hardware & faults** for raw ADC pin voltages, the DAC fault line
and optional INA228 bus data. A dash means unavailable. A pin reading does not
prove sensor presence. No current scale, thermistor curve or battery voltage is
assumed. **End monitoring** closes the session and requests the inhibited state.
Loss of telemetry means the physical output state is unknown.

### Files and checks

Each session creates `~/DischargeStation/runs/<UTC time>-<id>/` with `settings.json`
and `samples.csv`. The app uses device timestamps, writes each sample as it arrives,
and keeps only the last 300 readings in memory. USB logs end with a host disconnect
event when the session is closed. **Export CSV** downloads the most recent log.
See [protocol and data fields](docs/PROTOCOL.md).

```sh
python -m unittest discover -s pc -v
# Optional end-to-end checks
python -m pip install playwright
python -m playwright install chromium
python checks/gui.py
# Linux, after pio run, with g++, libcjson.so.1 and the PC dependencies
sh checks/serial.sh
```

The serial check compiles the firmware against GPIO, ADC and I²C stubs, then uses a
pseudo-terminal and pyserial. No hardware is driven. Tests do not establish safe
output levels, real calibration, physical USB behavior or Windows compatibility.
