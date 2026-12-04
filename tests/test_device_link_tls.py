"""Device Link transport-security tests.

No real socket is bound and no data leaves this PC.  The HTTPS path is checked
with a fake server so the TLS code can be verified without opening a port.
"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jarvis_core import core, device_link


class DeviceLinkTlsTests(unittest.TestCase):
    def setUp(self):
        self.tmp_obj = tempfile.TemporaryDirectory(prefix="jarvis-dl-tls-")
        self.tmp = Path(self.tmp_obj.name)
        self.old = {}
        for obj, name, value in (
            (core, "CONFIG_FILE", str(self.tmp / "config.json")),
            (core, "DATA_DIR", str(self.tmp / "data")),
            (core, "AUDIT_FILE", str(self.tmp / "audit.jsonl")),
        ):
            self.old[(obj, name)] = getattr(obj, name)
            setattr(obj, name, value)
        self.old_server = device_link._SERVER
        device_link._SERVER = None
        self.ip_patch = mock.patch.object(device_link, "lan_ip",
                                          return_value="192.168.1.50")
        self.ip_patch.start()
        self.addCleanup(self.ip_patch.stop)
        self.addCleanup(self._restore)

    def _restore(self):
        device_link._SERVER = self.old_server
        for (obj, name), value in self.old.items():
            setattr(obj, name, value)
        self.tmp_obj.cleanup()

    def test_certificate_is_created_locally_without_network(self):
        cert, key, message = device_link.ensure_certificate()
        self.assertTrue(cert and os.path.isfile(cert))
        self.assertTrue(key and os.path.isfile(key))
        self.assertIn("Nothing left this PC", message)
        with open(cert, "r", encoding="utf-8") as handle:
            pem = handle.read()
        self.assertIn("BEGIN CERTIFICATE", pem)
        context = device_link.tls_context()
        self.assertEqual(context.minimum_version.name, "TLSv1_2")

    def test_existing_certificate_is_reused(self):
        first = device_link.ensure_certificate()[0]
        second, _, message = device_link.ensure_certificate()
        self.assertEqual(first, second)
        self.assertIn("existing", message)

    def test_public_bind_addresses_are_refused(self):
        for host in ("8.8.8.8", "1.1.1.1", "example.com"):
            ok, reason = device_link.validate_bind_host(host)
            self.assertFalse(ok, host)
            self.assertIn("LAN-only", reason)

    def test_private_and_loopback_addresses_are_allowed(self):
        for host in ("0.0.0.0", "127.0.0.1", "192.168.1.5", "10.0.0.9",
                     "172.16.0.2", "::1", "localhost"):
            ok, _ = device_link.validate_bind_host(host)
            self.assertTrue(ok, host)

    def test_start_refuses_a_public_host(self):
        message = device_link.start_server(host="8.8.8.8", port=0, tls=False)
        self.assertIn("must never be exposed", message)
        self.assertIsNone(device_link._SERVER)

    def test_tls_setting_is_local_only(self):
        token = core.set_command_source("device_link")
        try:
            message = device_link.set_tls(True)
        finally:
            core.reset_command_source(token)
        self.assertIn("local user", message)
        self.assertFalse(device_link.tls_enabled())

    def test_status_reports_transport_and_warning(self):
        status = device_link.status_info()
        self.assertIn("scheme", status)
        self.assertEqual(status["scheme"], "http")
        # Warn only while the listener is actually running.
        self.assertEqual(status["warning"], "")
        fake = mock.MagicMock()
        fake.server_address = ("127.0.0.1", 8766)
        device_link._SERVER = fake
        self.assertIn("Plain HTTP", device_link.status_info()["warning"])

    def test_https_start_message_and_scheme(self):
        fake_server = mock.MagicMock()
        fake_server.server_address = ("127.0.0.1", 8766)
        fake_context = mock.MagicMock()
        with mock.patch.object(device_link.http.server, "ThreadingHTTPServer",
                               return_value=fake_server), \
             mock.patch.object(device_link, "tls_context", return_value=fake_context), \
             mock.patch.object(device_link.threading, "Thread") as thread:
            message = device_link.start_server(host="127.0.0.1", port=0, tls=True)
        self.assertIn("https://", message)
        self.assertIn("self-signed", message)
        fake_context.wrap_socket.assert_called_once()
        thread.return_value.start.assert_called_once()


if __name__ == "__main__":
    unittest.main(verbosity=2)
