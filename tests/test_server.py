import json
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import locus.server as server
from locus.server import Handler, LocusApp, main


class DemoApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.app = LocusApp(demo=True)
        server.APP = self.app
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.app.device.stop()
        server.APP = None

    def _json(self, path: str, method: str = "GET", payload: dict | None = None) -> dict:
        data = None if payload is None else json.dumps(payload).encode()
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=data,
            method=method,
            headers={"Content-Type": "application/json"} if payload is not None else {},
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            return json.loads(resp.read().decode())

    def test_state_is_demo_ready(self) -> None:
        state = self._json("/api/state")
        self.assertEqual(state["phase"], "ready")
        self.assertTrue(state["demo"])
        self.assertIn("version", state)

    def test_index_serves_app_shell(self) -> None:
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/", timeout=8) as resp:
            html = resp.read().decode()
        self.assertIn("Reset to real GPS", html)
        self.assertIn("Locus", html)

    def test_set_and_clear_via_api(self) -> None:
        set_snap = self._json(
            "/api/location",
            "POST",
            {"lat": 38.58037, "lon": -121.51341, "label": "Sutter Health Park"},
        )
        self.assertTrue(set_snap["simulated"])
        cleared = self._json("/api/clear", "POST")
        self.assertFalse(cleared["simulated"])
        self.assertIsNone(cleared["lat"])


class CliTests(unittest.TestCase):
    def test_rejects_non_localhost_bind(self) -> None:
        with self.assertRaises(SystemExit) as raised:
            main(["--bind", "0.0.0.0"])
        self.assertEqual(raised.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
