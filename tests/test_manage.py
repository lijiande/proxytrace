import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import run


class ManageTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = self.root / "config.json"
        self.pid = self.root / "instance.pid"
        self.pid.write_text("3456", encoding="utf-8")
        self.config.write_text('{"dashboard_port":18788}', encoding="utf-8")
        for name, value in [("proxytrace.config.config_path", self.config),
                            ("proxytrace.app.pid_file", self.pid)]:
            mock = patch(name, return_value=value)
            mock.start()
            self.addCleanup(mock.stop)

    def menu(self, choice):
        with patch("builtins.input", return_value=choice), patch("builtins.print"):
            return run._manage()

    def test_source_blocks_autostart(self):
        with patch("subprocess.call") as launch:
            for choice in ("1", "2"):
                self.assertEqual(self.menu(choice), 1)
            launch.assert_not_called()

    def test_missing_config_or_reserved_port(self):
        with patch("urllib.request.build_opener") as network, patch("subprocess.Popen") as start:
            for content in ("{}", '{"dashboard_port":8788}', "bad"):
                self.config.write_text(content, encoding="utf-8")
                for choice in ("3", "4", "5"):
                    self.assertEqual(self.menu(choice), 1)
            network.assert_not_called()
            start.assert_not_called()

    def test_stop_requires_matching_source_pid(self):
        for identity in ({}, {"source_pid": 111}, {"source_pid": 3456}):
            opener = MagicMock()
            opener.open.side_effect = [io.BytesIO(json.dumps(identity).encode()), io.BytesIO(b'{"ok":true}')]
            with patch("urllib.request.build_opener", return_value=opener):
                matched = identity.get("source_pid") == 3456
                self.assertEqual(self.menu("4"), 0 if matched else 1)
                self.assertEqual(opener.open.call_count, 2 if matched else 1)
                if matched:
                    self.assertEqual(opener.open.call_args.args[0], "http://127.0.0.1:18788/api/shutdown")
            self.assertTrue(self.pid.exists())
