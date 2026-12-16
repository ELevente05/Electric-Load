# Monitor protocol 1

Use CP2102 UART0 at 115200 baud, 8N1 without flow control. Each frame is one UTF-8
JSON object followed by LF. The controller discards oversized requests through LF.
It streams idle telemetry at approximately 10 Hz even without a host.

| Host request | Device behavior |
|---|---|
| `{"op":"hello","protocol":1}` | Responds with device, firmware, calibration and monitor-only capabilities. |
| `{"op":"heartbeat"}` | No reply. The PC sends this about every 400 ms. |
| `{"op":"stop"}` | Reasserts inhibit even before handshake. Responds with an idle stop ACK. Repetition is harmless. |
| prepare, arm, start, clear or other operation | Returns an inhibited error. There is no physical armed or running state. |
| Malformed request or unsupported hello version | Returns an invalid_request error. |

Example hello reply

```json
{"type":"hello","protocol":1,"device":"Discharge PCB","firmware":"monitor-1.0","calibration":"pending","ready":false,"modes":[],"channels":[],"monitor_only":true}
```

The host accepts only this monitor capability set. It waits up to 5 s for hello,
ends the session on 2 s without fresh samples, a repeated or decreasing device
timestamp, malformed telemetry or 4 s without browser polls. Reconnect explicitly.
A stop request or ACK cannot confirm physical contact position.

- `device_ms` is monotonic ESP time. USB samples have state idle, empty run ID,
  elapsed and step zero, interlocks false and reason Monitor only. The PC assigns
  a log ID and calculates elapsed seconds relative to the first device sample.
- `control_mv`, `shunt1_mv`, `overc_mv`, `combined_mv`, `flt_tor_mv` and
  `ts1_mv` through `ts4_mv` are MCU pin millivolts. These readings can saturate
  or float. `dac_flt_n` is the electrical level of the DAC fault input.
- `ina228` reports unavailable, bus_error, read_error, no_conversion or unverified.
  Only a matching manufacturer and device ID with conversion-ready status permits a
  diagnostic `vbus_v` value. Unavailable data is null. A board without U2 cannot
  measure terminal voltage via this path.
- `voltage_v`, `requested_a`, `current_a`, `peak_a`, `power_w`, `capacity_mah`,
  `energy_wh`, `cell_c`, `switch_c` and `min_group_v` are null over USB. CSV nulls
  are blank. A final host-only disconnected row has no device timestamp.
- The PC simulator is separate. Its local plan uses a SHA-256 digest of the saved
  UTF-8 payload and an arm token for one start. Each 100 ms interval integrates
  the preceding simulated current and simultaneous V × I. The CSV terminal
  snapshot carries the stop reason. There is no active serial control protocol.
