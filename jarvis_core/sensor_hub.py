"""Extensible external-sensor hub for ESP32, serial, MQTT and Home Assistant.

The PC sensors in :mod:`jarvis_core.sensors` use ``psutil`` and always report a
real value or an honest "unavailable".  This module does the same for external
hardware:

* every reading says where it came from;
* a missing port, library, broker or URL is reported as disconnected, never
  replaced with a guessed number;
* a simulated adapter is allowed only when the config explicitly says
  ``"simulated": true`` and every one of its readings is labelled
  ``SIMULATED``.

An ESP32 can speak any of the supported transports: raw JSON lines over USB
serial, MQTT topics, or a Home Assistant entity state.  Adding a new transport
means adding one small adapter class, not editing the voice pipeline.
"""
from __future__ import annotations

import json
import threading
import time
import urllib.request
from dataclasses import asdict, dataclass, field

from . import core

CONFIG_KEY = "external_sensors"
DEFAULT_TIMEOUT = 3.0


@dataclass
class Reading:
    key: str
    label: str
    value: object
    unit: str
    source: str
    available: bool
    simulated: bool = False
    note: str = ""
    at: float = field(default_factory=time.time)

    def as_dict(self) -> dict:
        return asdict(self)


class Adapter:
    """Minimal interface.  ``read`` must never invent a value."""

    kind = "base"

    def __init__(self, name: str = "", simulated: bool = False, **options):
        self.name = name or self.kind
        self.simulated = bool(simulated)
        self.options = options

    def read(self) -> list[Reading]:  # pragma: no cover - interface
        raise NotImplementedError

    def status(self) -> str:
        return f"{self.name}: {self.kind} adapter"

    def _unavailable(self, key: str, label: str, unit: str, note: str) -> Reading:
        source = f"{self.kind}:{self.name}"
        if self.simulated:
            note = "SIMULATED adapter, " + note
            source += ":simulated"
        return Reading(key, label, None, unit, source, False,
                       simulated=self.simulated, note=note)

    def _reading(self, key: str, label: str, value, unit: str,
                 note: str = "") -> Reading:
        source = f"{self.kind}:{self.name}"
        if self.simulated:
            source += ":simulated"
            note = ("SIMULATED - not hardware data" +
                    (("; " + note) if note else ""))
        return Reading(key, label, value, unit, source, True,
                       simulated=self.simulated, note=note)


def parse_json_reading(text: str) -> dict:
    """Parse one JSON object from a serial/MQTT device, rejecting junk.

    Accepts either a flat object (``{"temperature": 22.5}``) or a ``values``
    object.  Numbers only; strings for units are optional.
    """
    try:
        data = json.loads(str(text or "").strip())
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    values = data.get("values")
    if isinstance(values, dict):
        data = values
    out = {}
    units = data.get("units") if isinstance(data.get("units"), dict) else {}
    for key, value in data.items():
        if key == "units":
            continue
        if isinstance(value, bool):
            continue
        if isinstance(value, (int, float)):
            out[str(key)] = {"value": value,
                             "unit": str(units.get(key, ""))}
    return out


class SerialAdapter(Adapter):
    kind = "serial"

    def __init__(self, name="esp32", port="", baud=115200, simulated=False, **options):
        super().__init__(name, simulated, **options)
        self.port = str(port or "")
        self.baud = int(baud or 115200)
        self._ser = None
        self._lock = threading.Lock()

    def _open(self):
        if self._ser is not None:
            return self._ser
        if not self.port:
            raise RuntimeError("no serial port configured")
        try:
            import serial  # pyserial
        except Exception as exc:
            raise RuntimeError(f"pyserial is not installed ({exc})") from exc
        self._ser = serial.Serial(self.port, self.baud, timeout=0.5)
        return self._ser

    def read(self) -> list[Reading]:
        if self.simulated:
            return [self._reading("simulated_value", f"{self.name} simulated value",
                                  0.0, "", "explicitly simulated adapter")]
        with self._lock:
            try:
                port = self._open()
                line = port.readline().decode("utf-8", "replace")
            except Exception as exc:
                return [self._unavailable(
                    "serial", f"{self.name} serial", "",
                    f"disconnected: {core.truncate(str(exc), 160)}")]
        values = parse_json_reading(line)
        if not values:
            return [self._unavailable(
                "serial", f"{self.name} serial", "",
                "connected but no valid JSON reading arrived")]
        return [self._reading(key, f"{self.name} {key}", item["value"],
                              item["unit"], "one JSON line over serial")
                for key, item in values.items()]


class MqttAdapter(Adapter):
    kind = "mqtt"

    def __init__(self, name="mqtt", host="", port=1883, topic="", simulated=False,
                 **options):
        super().__init__(name, simulated, **options)
        self.host = str(host or "")
        self.port = int(port or 1883)
        self.topic = str(topic or "")
        self._last: dict = {}
        self._client = None
        self._lock = threading.Lock()

    def connect(self) -> None:
        if self._client is not None:
            return
        if not self.host or not self.topic:
            raise RuntimeError("broker host and topic are not configured")
        try:
            import paho.mqtt.client as mqtt
        except Exception as exc:
            raise RuntimeError(f"paho-mqtt is not installed ({exc})") from exc
        client = mqtt.Client()
        client.on_message = self._on_message
        client.connect(self.host, self.port, 10)
        client.subscribe(self.topic)
        client.loop_start()
        self._client = client

    def _on_message(self, _client, _userdata, message) -> None:
        values = parse_json_reading(getattr(message, "payload", b"").decode(
            "utf-8", "replace"))
        if values:
            with self._lock:
                self._last = values
                self._last["_at"] = time.time()

    def read(self) -> list[Reading]:
        if self.simulated:
            return [self._reading("simulated_value", f"{self.name} simulated value",
                                  0.0, "", "explicitly simulated adapter")]
        try:
            self.connect()
        except Exception as exc:
            return [self._unavailable(
                "mqtt", f"{self.name} MQTT", "",
                f"disconnected: {core.truncate(str(exc), 160)}")]
        with self._lock:
            values = dict(self._last)
        if not values:
            return [self._unavailable(
                "mqtt", f"{self.name} MQTT", "",
                "connected, no reading received yet (nothing invented)")]
        values.pop("_at", None)
        return [self._reading(key, f"{self.name} {key}", item["value"],
                              item["unit"], "last MQTT message")
                for key, item in values.items()]


class HomeAssistantAdapter(Adapter):
    kind = "home_assistant"

    def __init__(self, name="home_assistant", url="", token="", entity="",
                 simulated=False, **options):
        super().__init__(name, simulated, **options)
        self.url = str(url or "").rstrip("/")
        self.token = str(token or "")
        self.entity = str(entity or "")

    def read(self) -> list[Reading]:
        if self.simulated:
            return [self._reading("simulated_value", f"{self.name} simulated value",
                                  0.0, "", "explicitly simulated adapter")]
        if not self.url or not self.entity:
            return [self._unavailable(
                "home_assistant", f"{self.name} entity", "",
                "disconnected: url and entity are not configured")]
        if not self.token:
            return [self._unavailable(
                "home_assistant", f"{self.name} entity", "",
                "disconnected: no long-lived access token configured")]
        request = urllib.request.Request(
            f"{self.url}/api/states/{self.entity}",
            headers={"Authorization": f"Bearer {self.token}",
                     "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=DEFAULT_TIMEOUT) as response:
                payload = json.loads(response.read().decode("utf-8", "replace"))
        except Exception as exc:
            return [self._unavailable(
                "home_assistant", f"{self.name} entity", "",
                f"disconnected: {core.truncate(str(exc), 160)}")]
        state = payload.get("state") if isinstance(payload, dict) else None
        try:
            value = float(state)
        except (TypeError, ValueError):
            return [self._unavailable(
                "home_assistant", f"{self.name} entity", "",
                f"state '{state}' is not a number")]
        unit = ""
        attributes = payload.get("attributes")
        if isinstance(attributes, dict):
            unit = str(attributes.get("unit_of_measurement") or "")
        return [self._reading(self.entity, f"{self.name} {self.entity}", value,
                              unit, "Home Assistant REST state")]


_ADAPTERS = {
    "serial": SerialAdapter,
    "esp32": SerialAdapter,
    "mqtt": MqttAdapter,
    "home_assistant": HomeAssistantAdapter,
    "homeassistant": HomeAssistantAdapter,
}


def _build(spec: dict) -> Adapter | None:
    if not isinstance(spec, dict):
        return None
    kind = str(spec.get("kind") or "").strip().lower()
    factory = _ADAPTERS.get(kind)
    if factory is None:
        return None
    options = {k: v for k, v in spec.items() if k not in ("kind", "name", "simulated")}
    return factory(name=str(spec.get("name") or kind),
                   simulated=bool(spec.get("simulated", False)), **options)


def configured() -> list[Adapter]:
    """Build adapters from config.  Unknown kinds are ignored honestly."""
    specs = core.config_get(CONFIG_KEY, []) or []
    if isinstance(specs, dict):
        specs = [specs]
    if not isinstance(specs, list):
        return []
    return [adapter for adapter in (_build(spec) for spec in specs) if adapter]


def read_all() -> list[dict]:
    rows = []
    for adapter in configured():
        try:
            rows.extend(r.as_dict() for r in adapter.read())
        except Exception as exc:
            rows.append(Reading(
                adapter.kind, adapter.name, None, "", f"{adapter.kind}:{adapter.name}",
                False, simulated=adapter.simulated,
                note=f"adapter failed: {core.truncate(str(exc), 160)}").as_dict())
    return rows


def summary() -> str:
    adapters = configured()
    if not adapters:
        return "no external sensors configured (PC sensors only)"
    rows = read_all()
    real = [r for r in rows if r["available"] and not r["simulated"]]
    sim = [r for r in rows if r["simulated"]]
    off = [r for r in rows if not r["available"]]
    return (f"{len(adapters)} adapter(s); {len(real)} real reading(s); "
            f"{len(sim)} simulated; {len(off)} disconnected/unavailable")


def report() -> str:
    adapters = configured()
    if not adapters:
        return ("No external sensor adapters are configured. Configure "
                "'external_sensors' in config (serial/ESP32, MQTT or Home "
                "Assistant) to add real hardware.")
    lines = []
    for row in read_all():
        if not row["available"]:
            value = "unavailable (" + (row["note"] or "no data") + ")"
        else:
            value = f"{row['value']} {row['unit']}".strip()
        tag = "SIMULATED" if row["simulated"] else "real"
        lines.append(f"- {row['label']}: {value} "
                     f"[{row['source']}; {tag}]")
    return "\n".join(lines)


def sensor_hub_operation(action: str = "status", name: str = "") -> str:
    """Inspect external ESP32/serial/MQTT/Home Assistant sensors honestly."""
    a = (action or "status").strip().lower()
    if a in ("read", "all", "values"):
        rows = read_all()
        if not rows:
            return report()
        if name:
            key = name.lower()
            rows = [r for r in rows if key in r["label"].lower()
                    or key in r["source"].lower()]
        return "\n".join(
            f"- {r['label']}: " +
            (f"{r['value']} {r['unit']}".strip() if r["available"]
             else "unavailable (" + (r["note"] or "no data") + ")") +
            f" [{'SIMULATED' if r['simulated'] else 'real'}; {r['source']}]"
            for r in rows) or f"No external sensor matches '{name}'."
    if a in ("configured", "adapters", "list"):
        adapters = configured()
        if not adapters:
            return "No external sensor adapters configured."
        return "\n".join(f"- {a.name} ({a.kind}); simulated={a.simulated}"
                         for a in adapters)
    if a in ("status", "summary", "report"):
        return summary() + "\n" + report()
    return "Unknown external sensor action. Use status, list or read."
