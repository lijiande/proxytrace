import hashlib
import io
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from proxytrace import upgrade


class UpgradeTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.backup = self.root / "backups" / "sample"
        self.backup.mkdir(parents=True)
        self.temp = self.backup / "temp"
        self.temp.mkdir()

    def test_release_page_on_rate_limit(self):
        from urllib.error import HTTPError
        from unittest.mock import MagicMock

        page = MagicMock()
        page.__enter__.return_value = page
        page.geturl.return_value = f"https://github.com/{upgrade.REPO}/releases/tag/v9.8.7"
        page.read.return_value = b"<p>SHA-256</p>\n<p>" + b"a"*64 + b"</p>"
        limit = HTTPError("test", 403, "limited", {"X-RateLimit-Remaining": "0"}, io.BytesIO())
        with patch.object(upgrade, "urlopen", side_effect=[limit, page]):
            tag, url, digest = upgrade.latest()
            self.assertEqual(tag, "v9.8.7")
            self.assertTrue(url.endswith("/v9.8.7/ProxyTrace-v9.8.7-windows-x64.zip"))
            self.assertEqual(digest, "a"*64)
        page.read.return_value = b"missing checksum"
        with patch.object(upgrade, "urlopen", return_value=page), self.assertRaises(ValueError):
            upgrade._public_release()

    def test_versions(self):
        self.assertGreater(upgrade.version("v0.10.0"), upgrade.version("0.9.0"))
        with self.assertRaises(ValueError):
            upgrade.version("v1.0.0-dev")

    def test_reject_bad_download(self):
        for name, bad_digest in [("config.json", False), ("_internal/../data/test", False),
                                 ("ProxyTrace.exe", True)]:
            stream = io.BytesIO()
            with zipfile.ZipFile(stream, "w") as z:
                z.writestr("ProxyTrace/" + name, "invalid")
            blob = stream.getvalue()
            digest = "0" * 64 if bad_digest else hashlib.sha256(blob).hexdigest()
            with tempfile.TemporaryDirectory() as folder, patch.object(
                    upgrade, "urlopen", return_value=io.BytesIO(blob)):
                with self.assertRaises(ValueError):
                    upgrade.download("unused", digest, Path(folder))

    @patch.object(upgrade, "stop_app", return_value=False)
    def test_custom_database_and_rollback(self, stop):
        cfg = self.root / "config.json"
        cfg.write_text('{"db_path":"custom.db","retention_days":0}', encoding="utf-8")
        conn = sqlite3.connect(self.root / "custom.db")
        self.addCleanup(conn.close)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE sample (n INTEGER)")
        conn.execute("INSERT INTO sample VALUES (42)")
        conn.commit()
        exe = self.root / "ProxyTrace.exe"
        exe.write_bytes(b"old")
        package = self.temp / "ProxyTrace"
        package.mkdir()
        (package / exe.name).write_bytes(b"new")
        with self.assertRaises(OSError):
            upgrade.install(self.root, package, self.backup)
        self.assertEqual(exe.read_bytes(), b"old")
        self.assertEqual(cfg.read_bytes(), (self.backup / "config.json").read_bytes())
        copy = sqlite3.connect(self.backup / "traffic.db")
        self.addCleanup(copy.close)
        self.assertEqual(copy.execute("SELECT n FROM sample").fetchone(), (42,))
