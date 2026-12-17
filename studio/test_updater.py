"""Regression tests for the installed version and online update agreement."""
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import updater


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.base = self.root / "studio"
        self.base.mkdir()
        self.project = self.base / "projects" / "user.obj"
        self.project.parent.mkdir()
        self.project.write_bytes(b"private project")
        self.set_version("0.21.11")
        for n in updater.FILES - {"version.json"}:
            (self.base / n).write_bytes(b"# old program\n")

    def set_version(self, value):
        (self.base / "version.json").write_text(json.dumps({"version":value}), encoding="utf-8")

    def archive(self, value):
        p = self.root / "release.zip"
        with zipfile.ZipFile(p, "w") as z:
            for n in updater.FILES:
                z.writestr(n, json.dumps({"version":value}) if n=="version.json" else "# new program\n")
        return p

    def test_actual_version_read_each_time(self):
        self.assertEqual(updater.current_version(self.base), "0.21.11")
        self.set_version("0.21.12")
        self.assertEqual(updater.current_version(self.base), "0.21.12")

    def test_equal_version_no_download_decision(self):
        self.assertEqual(updater.version_status(updater.current_version(self.base), "0.21.11"), "latest")
        self.assertEqual(updater.version_status("0.21.0", "0.21"), "latest")

    def test_older_and_newer(self):
        self.assertEqual(updater.version_status("0.21.11", "0.21.9"), "older")
        self.assertEqual(updater.version_status("0.21.11", "0.21.12"), "newer")

    def test_identical_zip_is_noop(self):
        self.assertIsNone(updater.install(self.base, self.archive("0.21.11")))
        self.assertFalse((self.base / "update_backups").exists())
        self.assertEqual((self.base / "studio.py").read_bytes(), b"# old program\n")

    def test_install_downgrade_rejected(self):
        with self.assertRaisesRegex(ValueError, "不會降級"):
            updater.install(self.base, self.archive("0.21.10"))
        self.assertEqual(updater.current_version(self.base), "0.21.11")

    def test_manifest_zip_mismatch(self):
        with self.assertRaisesRegex(ValueError, "不一致"):
            updater.install(self.base, self.archive("0.21.12"), expected_version="0.21.13")
        self.assertFalse((self.base / "update_backups").exists())

    def test_upgrade_and_repeat(self):
        p = self.archive("0.21.12")
        self.assertEqual(updater.install(self.base, p, expected_version="0.21.12"), "0.21.12")
        self.assertEqual(updater.current_version(self.base), "0.21.12")
        self.assertEqual(self.project.read_bytes(), b"private project")
        self.assertEqual((self.base / "studio.py").read_bytes(), b"# new program\n")
        self.assertEqual([x.name for x in updater.old_backups(self.base)], ["0.21.11"])
        self.assertIsNone(updater.install(self.base, p))

    def test_manifest_request_refresh(self):
        with patch("updater.urllib.request.urlopen") as open_url:
            updater.secure_open("https://example.invalid/update.json", 15, fresh=True)
            req = open_url.call_args.args[0]
            self.assertEqual(req.get_header("Cache-control"), "no-cache")

if __name__ == "__main__":
    unittest.main()
