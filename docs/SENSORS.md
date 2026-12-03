# Sensors: real readings only

`jarvis_core/sensors.py` reports PC sensor data from the operating system. It
does not invent numbers.

## What is read

| Reading | Source | Notes |
|---|---|---|
| CPU load, memory, disk | `psutil` | Percentages at call time |
| Uptime | `psutil.boot_time` | Seconds |
| Network sent/received | `psutil.net_io_counters` | Cumulative bytes since boot |
| Battery | `psutil.sensors_battery` | Percent, plugged-in, seconds left when known |
| Temperature | `psutil.sensors_temperatures` | Only when the PC/psutil exposes it |
| Fan speed | `psutil.sensors_fans` | Only when the PC/psutil exposes it |

If a sensor is missing, the reading is returned with `available: false` and a
note such as `not exposed by this PC`. It is never replaced with `0` or a
plausible-looking value.

## Where it is used

- The `sensor_operation` tool: `read` or `list`, with an optional name filter
  such as `battery`, `temperature`, `fan`, `cpu`, `memory`, `disk` or `net`.
- Diagnostics: a `Sensors` row with a one-line summary, and
  `diagnostics_operation("sensors")` for the full report.

## Honest limits

- This is PC telemetry, not a robot sensor bus.
- Many Windows laptops expose no temperature or fan data through `psutil`; the
  report says so.
- A robot adapter must provide and label its own hardware sensors. No robot
  sensor data is available in this release.
- Network counters are cumulative and are not a speed measurement.

## Tests

`tests/test_sensors.py` patches `psutil` to cover present, missing and failing
sensors. It asserts that missing values are `None` with an `available: false`
reading, never zero.
