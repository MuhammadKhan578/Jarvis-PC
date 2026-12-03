"""Real PC sensors, reported honestly.

Every reading in this module comes from ``psutil`` or the operating system.  If a
sensor does not exist on this machine (many Windows laptops expose no
temperature or fan data), the reading is returned as unavailable with a note.
Nothing is simulated and no missing value is filled in with a guess.

This is not a robotics sensor bus.  A real robot adapter must provide its own
sensor readings and label them as hardware data.
"""
from __future__ import annotations

import os
import platform
import time
from dataclasses import asdict, dataclass

import psutil


@dataclass(frozen=True)
class Reading:
    key: str
    label: str
    value: object
    unit: str
    source: str
    available: bool
    note: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


def _safe(key: str, label: str, unit: str, source: str,
          reader) -> Reading:
    try:
        value = reader()
    except Exception as exc:
        return Reading(key, label, None, unit, source, False,
                       f"unavailable: {exc}")
    if value is None:
        return Reading(key, label, None, unit, source, False,
                       "not exposed by this PC")
    return Reading(key, label, value, unit, source, True)


def _battery() -> Reading:
    reader = getattr(psutil, "sensors_battery", None)
    if not callable(reader):
        return Reading("battery", "Battery", None, "percent",
                       "psutil.sensors_battery", False,
                       "this psutil build has no battery sensor API")

    def read():
        info = reader()
        if info is None:
            return None
        return {"percent": round(float(info.percent), 1),
                "plugged_in": bool(info.power_plugged),
                "seconds_left": (None if info.secsleft in
                                 (psutil.POWER_TIME_UNLIMITED,
                                  psutil.POWER_TIME_UNKNOWN)
                                 else int(info.secsleft))}
    return _safe("battery", "Battery", "percent", "psutil.sensors_battery", read)


def _temperatures() -> list[Reading]:
    out: list[Reading] = []
    reader = getattr(psutil, "sensors_temperatures", None)
    if not callable(reader):
        return [Reading("temperature", "Temperature", None, "celsius",
                        "psutil.sensors_temperatures", False,
                        "this psutil build has no temperature sensor API")]
    try:
        groups = reader() or {}
    except Exception as exc:
        return [Reading("temperature", "Temperature", None, "celsius",
                        "psutil.sensors_temperatures", False,
                        f"unavailable: {exc}")]
    if not groups:
        return [Reading("temperature", "Temperature", None, "celsius",
                        "psutil.sensors_temperatures", False,
                        "not exposed by this PC")]
    for group, entries in groups.items():
        for entry in entries:
            label = f"{group}:{entry.label or 'sensor'}"
            out.append(Reading(f"temperature:{label}", label, round(float(entry.current), 1),
                               "celsius", "psutil.sensors_temperatures", True))
    return out


def _fans() -> list[Reading]:
    out: list[Reading] = []
    reader = getattr(psutil, "sensors_fans", None)
    if not callable(reader):
        return [Reading("fan", "Fan", None, "rpm", "psutil.sensors_fans", False,
                        "this psutil build has no fan sensor API")]
    try:
        groups = reader() or {}
    except Exception as exc:
        return [Reading("fan", "Fan", None, "rpm", "psutil.sensors_fans", False,
                        f"unavailable: {exc}")]
    if not groups:
        return [Reading("fan", "Fan", None, "rpm", "psutil.sensors_fans", False,
                        "not exposed by this PC")]
    for group, entries in groups.items():
        for entry in entries:
            label = f"{group}:{entry.label or 'fan'}"
            out.append(Reading(f"fan:{label}", label, int(entry.current), "rpm",
                               "psutil.sensors_fans", True))
    return out


def _system() -> list[Reading]:
    mem = psutil.virtual_memory()
    cpu = psutil.cpu_percent(interval=0.05)
    disk = psutil.disk_usage(os.path.abspath(os.sep))
    net = psutil.net_io_counters()
    return [
        Reading("cpu", "CPU load", round(float(cpu), 1), "percent", "psutil", True),
        Reading("memory", "Memory used", round(float(mem.percent), 1), "percent",
                "psutil", True),
        Reading("disk", "Disk used", round(float(disk.percent), 1), "percent",
                "psutil", True),
        Reading("uptime", "Uptime", round(time.time() - psutil.boot_time(), 0),
                "seconds", "psutil.boot_time", True),
        Reading("net_sent", "Network sent", int(net.bytes_sent), "bytes",
                "psutil.net_io_counters", True,
                "cumulative since boot"),
        Reading("net_recv", "Network received", int(net.bytes_recv), "bytes",
                "psutil.net_io_counters", True,
                "cumulative since boot"),
    ]


def read_all() -> list[dict]:
    readings = _system()
    readings.append(_battery())
    readings.extend(_temperatures())
    readings.extend(_fans())
    return [item.as_dict() for item in readings]


def available_readings() -> list[dict]:
    return [r for r in read_all() if r.get("available")]


def unavailable_readings() -> list[dict]:
    return [r for r in read_all() if not r.get("available")]


def _fmt_value(item: dict) -> str:
    if not item.get("available"):
        return "unavailable (" + str(item.get("note") or "no data") + ")"
    value = item.get("value")
    unit = item.get("unit") or ""
    if isinstance(value, dict):
        parts = [f"{k}={v}" for k, v in value.items()]
        return ", ".join(parts)
    if unit == "seconds":
        return f"{int(value)} s"
    return f"{value} {unit}".strip()


def summary() -> str:
    """One-line honest summary for diagnostics."""
    readings = read_all()
    real = [r for r in readings if r.get("available")]
    missing = [r for r in readings if not r.get("available")]
    detail = ", ".join(f"{r['label']}={_fmt_value(r)}" for r in real[:4])
    missing_keys = ", ".join(sorted({str(r['key']).split(':')[0] for r in missing}))
    if missing_keys:
        return f"{len(real)} real reading(s): {detail}; unavailable: {missing_keys}"
    return f"{len(real)} real reading(s): {detail}"


def report() -> str:
    lines = [f"Platform: {platform.platform()}"]
    for item in read_all():
        lines.append(f"- {item['label']}: {_fmt_value(item)} "
                     f"[{item['source']}; real={'yes' if item['available'] else 'no'}]")
    return "\n".join(lines)


def sensor_operation(action: str = "read", name: str = "") -> str:
    """Read real PC sensors without inventing missing values.

    action:
      read  - show every available reading and every unavailable sensor
      list  - short list of readings
    name:
      optional filter such as battery, temperature, fan, cpu, memory, disk or net
    """
    act = (action or "read").strip().lower()
    if act not in ("read", "list", "status", "show"):
        return "Unknown sensor action. Use read or list."
    readings = read_all()
    key = (name or "").strip().lower()
    if key:
        readings = [r for r in readings
                    if key in str(r["key"]).lower() or key in str(r["label"]).lower()]
    if not readings:
        return f"No real sensor matches '{name}'."
    if act == "list":
        return "\n".join(f"- {r['label']}: {_fmt_value(r)}" for r in readings)
    lines = []
    for r in readings:
        lines.append(f"- {r['label']}: {_fmt_value(r)} "
                     f"[source {r['source']}; real={'yes' if r['available'] else 'no'}]")
    return "\n".join(lines)
