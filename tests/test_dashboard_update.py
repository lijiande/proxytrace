import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from proxytrace import dashboard, upgrade


class DashboardUpdateTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.server = dashboard.TraceServer(("127.0.0.1", 0), str(Path(temp.name, "test.db")), lambda: None)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.opener = build_opener(ProxyHandler({}))

    def post(self, action, payload, origin=None):
        request = Request(self.url + "/api/update/" + action, json.dumps(payload).encode(),
                          headers={"Origin": origin or self.url, "Content-Type": "application/json"})
        with self.opener.open(request, timeout=3) as response:
            return json.load(response)

    @patch.object(upgrade, "launch_worker")
    @patch.object(upgrade, "latest", return_value=("v9.0.0", "example", "a"*64))
    def test_install_requires_same_origin_and_checked_release(self, latest, launch):
        with patch.object(dashboard.sys, "frozen", True, create=True):
            info = self.post("check", {})
            self.assertTrue(info["available"])
            launch.assert_not_called()
            for body, origin in [({}, None), ({"token": info["token"]}, "https://example.org")]:
                with self.assertRaises(HTTPError) as err:
                    self.post("install", body, origin)
                err.exception.close()
                self.assertIn(err.exception.code, (403, 409))
            launch.assert_not_called()
            self.assertTrue(self.post("install", {"token": info["token"]})["ok"])
            launch.assert_called_once_with("v9.0.0", "a"*64)
            with self.assertRaises(HTTPError) as replay:
                self.post("install", {"token": info["token"]})
            replay.exception.close()
            launch.assert_called_once()

    @patch.object(upgrade, "latest", return_value=("v9.0.0", "example", "a"*64))
    def test_source_only_checks(self, latest):
        self.assertIsNone(self.post("check", {})["token"])
        latest.side_effect = OSError
        with self.assertRaises(HTTPError) as error:
            self.post("check", {})
        error.exception.close()
        self.assertEqual(error.exception.code, 502)
