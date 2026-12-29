import json
import os
import threading
import time
import unittest
from unittest.mock import patch

import test_setup
from discovery import Discovery, configured, endpoint


class DiscoveryTests(unittest.TestCase):
    def test_binding(self):
        with patch.dict(os.environ, BIND_IP="192.168.2.3", WEB_PORT="18443", HC_LAN_DISCOVERY="0"):
            self.assertIsNone(configured().address)
            self.assertEqual(endpoint(), ("192.168.2.3", 18443))
            for value in ["0.0.0.0", "127.0.0.1", "8.8.8.8", "172.32.1.1", "::1"]:
                os.environ["BIND_IP"] = value
                with self.assertRaises(ValueError):
                    endpoint()

    def test_expires_without_http_traffic(self):
        seen = []
        started, stopped = threading.Event(), threading.Event()

        def publish(*args):
            seen.append(args)
            started.set()
            return stopped.set

        discovery = Discovery(("192.168.1.2", 8443), publish)
        self.addCleanup(discovery.update)
        discovery.update("pair", "Home", time.monotonic() + 0.25)
        self.assertTrue(started.wait(1))
        self.assertTrue(stopped.wait(2))
        self.assertEqual(seen, [("192.168.1.2", 8443, "pair", "Home")])

    def test_setup_invites_cancellation_and_pairing(self):
        s = test_setup.SetupTest()
        self.addCleanup(s.doCleanups)
        with patch("app.configured") as factory:
            s.setUp()
            monitor = factory.return_value
            monitor.status = "Idle"
            monitor.update.assert_called_once_with("setup", "HomeCloud Setup")
            s.login()
            monitor.update.assert_called_with()
            s.post("/storage", action="save", label="Mobile Files", path="Existing", destination_id="")
            key = json.loads((s.config/"settings.json").read_text())["destinations"][0]["id"]
            s.post("/devices", action="generate", name="Private phone", allowed=key)
            mode, name, deadline = monitor.update.call_args.args
            self.assertEqual((mode, name), ("pair", "Home"))
            self.assertTrue(290 < deadline - time.monotonic() <= 300)
            second = s.client.application.test_client()
            with second.session_transaction() as session:
                session.update(admin=True, csrf="other")
            second.post("/devices", data=dict(action="generate", csrf="other", name="Other", allowed=key))
            later = monitor.update.call_args.args[2]
            s.post("/devices", action="cancel")
            monitor.update.assert_called_with("pair", "Home", later)
            second.post("/devices", data=dict(action="cancel", csrf="other"))
            monitor.update.assert_called_with()
            s.post("/devices", action="generate", name="Test", allowed=key)
            with patch("devices.qr_image", side_effect=lambda text: text), \
                 patch("devices.ssl.PEM_cert_to_DER_cert", return_value=b"test"):
                (s.config/"cert.pem").write_text("demo")
                code = json.loads(s.client.get("/devices/qr").data)["code"]
            reply = s.client.post("/api/v1/pair", json={"code": code})
            self.assertEqual(reply.status_code, 201)
            monitor.update.assert_called_with()
