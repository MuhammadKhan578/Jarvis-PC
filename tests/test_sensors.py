"""Tests for real-sensor reporting.  No hardware is required."""
from __future__ import annotations

import unittest
from unittest import mock

from jarvis_core import sensors


class ReadingTests(unittest.TestCase):
    def test_system_readings_are_real_percentages(self):
        with mock.patch.object(sensors.psutil, "cpu_percent", return_value=12.5), \
             mock.patch.object(sensors.psutil, "virtual_memory",
                               return_value=mock.Mock(percent=44.0)), \
             mock.patch.object(sensors.psutil, "disk_usage",
                               return_value=mock.Mock(percent=65.0)), \
             mock.patch.object(sensors.psutil, "net_io_counters",
                               return_value=mock.Mock(bytes_sent=10, bytes_recv=20)), \
             mock.patch.object(sensors.psutil, "boot_time", return_value=0):
            readings = {r.key: r.as_dict() for r in sensors._system()}
        self.assertEqual(readings["cpu"]["value"], 12.5)
        self.assertEqual(readings["memory"]["value"], 44.0)
        self.assertEqual(readings["disk"]["value"], 65.0)
        self.assertTrue(readings["cpu"]["available"])
        self.assertEqual(readings["cpu"]["source"], "psutil")

    def test_battery_reading(self):
        info = mock.Mock(percent=73.4, power_plugged=True,
                         secsleft=sensors.psutil.POWER_TIME_UNLIMITED)
        with mock.patch.object(sensors.psutil, "sensors_battery", return_value=info):
            reading = sensors._battery().as_dict()
        self.assertTrue(reading["available"])
        self.assertEqual(reading["value"]["percent"], 73.4)
        self.assertTrue(reading["value"]["plugged_in"])
        self.assertIsNone(reading["value"]["seconds_left"])

    def test_missing_battery_is_not_invented(self):
        with mock.patch.object(sensors.psutil, "sensors_battery", return_value=None):
            reading = sensors._battery().as_dict()
        self.assertFalse(reading["available"])
        self.assertIsNone(reading["value"])
        self.assertIn("not exposed", reading["note"])

    def test_missing_temperature_is_not_invented(self):
        with mock.patch.object(sensors.psutil, "sensors_temperatures",
                               return_value={}, create=True):
            readings = sensors._temperatures()
        self.assertEqual(len(readings), 1)
        self.assertFalse(readings[0].available)
        self.assertIsNone(readings[0].value)
        self.assertIn("not exposed", readings[0].note)

    def test_temperature_entries_are_reported(self):
        entry = mock.Mock(label="Package", current=51.2)
        with mock.patch.object(sensors.psutil, "sensors_temperatures",
                               return_value={"coretemp": [entry]}, create=True):
            readings = sensors._temperatures()
        self.assertEqual(len(readings), 1)
        self.assertTrue(readings[0].available)
        self.assertEqual(readings[0].value, 51.2)
        self.assertEqual(readings[0].unit, "celsius")

    def test_fan_entries_are_reported(self):
        entry = mock.Mock(label="cpu_fan", current=1800)
        with mock.patch.object(sensors.psutil, "sensors_fans",
                               return_value={"thinkpad": [entry]}, create=True):
            readings = sensors._fans()
        self.assertEqual(readings[0].value, 1800)
        self.assertEqual(readings[0].unit, "rpm")

    def test_sensor_error_is_unavailable_not_zero(self):
        with mock.patch.object(sensors.psutil, "sensors_temperatures",
                               side_effect=OSError("blocked"), create=True):
            readings = sensors._temperatures()
        self.assertFalse(readings[0].available)
        self.assertIsNone(readings[0].value)
        self.assertIn("unavailable", readings[0].note)


class ReportTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(sensors, "read_all", return_value=[
            {"key": "cpu", "label": "CPU load", "value": 10.0, "unit": "percent",
             "source": "psutil", "available": True, "note": ""},
            {"key": "temperature", "label": "Temperature", "value": None,
             "unit": "celsius", "source": "psutil", "available": False,
             "note": "not exposed by this PC"},
        ])
        self.addCleanup(patcher.stop)
        patcher.start()

    def test_summary_names_unavailable_sensors(self):
        text = sensors.summary()
        self.assertIn("1 real reading", text)
        self.assertIn("unavailable", text)
        self.assertIn("temperature", text)

    def test_report_labels_real_and_missing(self):
        text = sensors.report()
        self.assertIn("real=yes", text)
        self.assertIn("real=no", text)
        self.assertIn("not exposed", text)

    def test_sensor_operation_can_filter(self):
        text = sensors.sensor_operation("read", "cpu")
        self.assertIn("CPU load", text)
        self.assertNotIn("Temperature", text)

    def test_unknown_action(self):
        self.assertIn("Unknown sensor action", sensors.sensor_operation("write"))

    def test_no_match(self):
        self.assertIn("No real sensor", sensors.sensor_operation("read", "laser"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
