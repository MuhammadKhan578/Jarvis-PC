"""Tests for the external sensor hub.

No real serial, MQTT broker, or Home Assistant instance is contacted.  The
adapters report disconnected/unavailable honestly.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jarvis_core import core, sensor_hub


class SensorHubTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="jarvis-sensor-hub-")
        self.old_cfg = core.CONFIG_FILE
        self.old_data = core.DATA_DIR
        core.CONFIG_FILE = str(Path(self.tmp.name) / "config.json")
        core.DATA_DIR = str(Path(self.tmp.name) / "data")

    def tearDown(self):
        core.CONFIG_FILE = self.old_cfg
        core.DATA_DIR = self.old_data
        self.tmp.cleanup()

    def test_no_adapters_is_honest(self):
        core.save_config({"external_sensors": []})
        self.assertIn("no external sensors configured", sensor_hub.summary())
        self.assertIn("No external sensor adapters", sensor_hub.report())

    def test_parse_json_reading_rejects_junk(self):
        self.assertEqual(sensor_hub.parse_json_reading("not json"), {})
        self.assertEqual(sensor_hub.parse_json_reading("[]"), {})
        self.assertEqual(sensor_hub.parse_json_reading('{"a":"x"}'), {})
        self.assertEqual(
            sensor_hub.parse_json_reading('{"temp":22.5,"units":{"temp":"C"}}'),
            {"temp": {"value": 22.5, "unit": "C"}})

    def test_serial_missing_port_is_unavailable_not_invented(self):
        adapter = sensor_hub.SerialAdapter(name="esp32", port="")
        row = adapter.read()[0]
        self.assertFalse(row.available)
        self.assertIn("disconnected", row.note)
        self.assertIsNone(row.value)

    def test_serial_missing_pyserial_is_honest(self):
        real_import = __import__

        def fake_import(name, *args, **kwargs):
            if name == "serial":
                raise ImportError("no pyserial")
            return real_import(name, *args, **kwargs)

        adapter = sensor_hub.SerialAdapter(name="esp32", port="COM9")
        with mock.patch("builtins.__import__", side_effect=fake_import):
            row = adapter.read()[0]
        self.assertFalse(row.available)
        self.assertIn("pyserial", row.note)

    def test_mqtt_missing_config_is_unavailable(self):
        adapter = sensor_hub.MqttAdapter(name="lab", host="", topic="")
        row = adapter.read()[0]
        self.assertFalse(row.available)
        self.assertIn("not configured", row.note)

    def test_home_assistant_missing_token_is_unavailable(self):
        adapter = sensor_hub.HomeAssistantAdapter(
            name="ha", url="http://homeassistant.local:8123",
            entity="sensor.temp", token="")
        row = adapter.read()[0]
        self.assertFalse(row.available)
        self.assertIn("token", row.note)

    def test_home_assistant_real_value_is_labeled_real(self):
        adapter = sensor_hub.HomeAssistantAdapter(
            name="ha", url="http://ha.local:8123", token="tok",
            entity="sensor.room_temp")

        class FakeResponse:
            def read(self):
                return json.dumps({"state": "23.4", "attributes": {
                    "unit_of_measurement": "C"}}).encode()

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        with mock.patch.object(sensor_hub.urllib.request, "urlopen",
                               return_value=FakeResponse()):
            row = adapter.read()[0]
        self.assertTrue(row.available)
        self.assertFalse(row.simulated)
        self.assertEqual(row.value, 23.4)
        self.assertEqual(row.unit, "C")
        self.assertIn("Home Assistant", row.note)

    def test_simulated_adapter_is_explicitly_labelled(self):
        adapter = sensor_hub.SerialAdapter(name="demo", simulated=True)
        row = adapter.read()[0]
        self.assertTrue(row.available)
        self.assertTrue(row.simulated)
        self.assertIn("SIMULATED", row.note)
        self.assertIn("simulated", row.source)

    def test_configured_reads_and_summarizes(self):
        core.save_config({"external_sensors": [
            {"kind": "serial", "name": "esp32", "port": ""},
            {"kind": "serial", "name": "demo", "simulated": True},
        ]})
        rows = sensor_hub.read_all()
        self.assertEqual(len(rows), 2)
        report = sensor_hub.report()
        self.assertIn("disconnected", report)
        self.assertIn("SIMULATED", report)
        summary = sensor_hub.summary()
        self.assertIn("2 adapter(s)", summary)
        self.assertIn("1 simulated", summary)


if __name__ == "__main__":
    unittest.main(verbosity=2)
