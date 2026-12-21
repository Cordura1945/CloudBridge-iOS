"""API authentication, safety rules and secret redaction."""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cloudbridge import db as D  # noqa: E402
from cloudbridge.api import App, serve  # noqa: E402
from cloudbridge.config import Config  # noqa: E402
from cloudbridge.providers.icloud import ICloudPhotos  # noqa: E402
from cloudbridge.security import (REDACTOR, SafetyError, assert_safe_icloudpd, assert_safe_proton,  # noqa: E402
                                  assert_safe_rclone, generate_token, hash_token)


class SafetyTests(unittest.TestCase):
    def test_icloud_delete_options_blocked(self):
        for flag in ("--keep-icloud-recent-days", "--keep-icloud-recent-days=0", "--delete-after-download",
                     "--auto-delete", "--delete-list"):
            with self.assertRaises(SafetyError):
                assert_safe_icloudpd(["icloudpd", "--username", "a", flag])
        assert_safe_icloudpd(["icloudpd", "--username", "a", "--size", "original"])

    def test_icloud_phase_args_are_safe(self):
        cfg = Config(data_dir=Path("/tmp/x"), staging_dir=Path("/tmp/x/s"))
        p = ICloudPhotos({"id": "a1", "username": "u@example.com", "provider": "icloud_photos"},
                         Path(tempfile.mkdtemp()), cfg)
        for sel in ({"mode": "library"}, {"mode": "test"}, {"mode": "albums", "albums": ["X"]}):
            for ph in p.phases(sel, "year_month"):
                argv = p._base() + p._phase_args(ph, Path("/tmp/x/s"))
                assert_safe_icloudpd(argv)
                self.assertIn("original", argv)

    def test_rclone_and_proton_destructive_blocked(self):
        for cmd in (["rclone", "sync", "a", "b"], ["rclone", "delete", "x"], ["rclone", "copy", "--delete-after"]):
            with self.assertRaises(SafetyError):
                assert_safe_rclone(cmd)
        assert_safe_rclone(["rclone", "copyto", "a", "proton:b", "--immutable"])
        with self.assertRaises(SafetyError):
            assert_safe_proton(["proton-drive", "filesystem", "delete", "/x"])
        with self.assertRaises(SafetyError):
            assert_safe_proton(["proton-drive", "filesystem", "upload", "a", "/b", "--conflict-strategy", "replace"])
        assert_safe_proton(["proton-drive", "filesystem", "upload", "a", "/b", "--conflict-strategy", "skip"])

    def test_redaction(self):
        REDACTOR.add("SuperSecret123")
        self.assertEqual(REDACTOR.redact("pw=SuperSecret123!"), "pw=***!")
        REDACTOR.remove("SuperSecret123")


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._td = tempfile.TemporaryDirectory()
        tmp = Path(cls._td.name)
        cls.config = Config(data_dir=tmp / "data", staging_dir=tmp / "data" / "staging")
        cls.config.ensure_dirs()
        cls.db = D.Database(cls.config.db_path)
        cls.token = generate_token()
        cls.app = App(cls.config, cls.db, hash_token(cls.token))
        cls.server = serve(cls.app, "127.0.0.1", 0)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls._td.cleanup()

    def call(self, method, path, body=None, token=None):
        req = urllib.request.Request(self.base + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None)
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        if body is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_health_is_public_everything_else_requires_token(self):
        self.assertEqual(self.call("GET", "/api/v1/health")[0], 200)
        self.assertEqual(self.call("GET", "/api/v1/status")[0], 401)
        self.assertEqual(self.call("GET", "/api/v1/status", token="cb_wrong")[0], 401)
        code, body = self.call("GET", "/api/v1/status", token=self.token)
        self.assertEqual(code, 200)
        self.assertIn("disk", body)

    def test_accounts_and_overwrite_policy_rejected(self):
        code, acc = self.call("POST", "/api/v1/accounts", {"provider": "icloud_photos", "username": "x@example.com"},
                              token=self.token)
        self.assertEqual(code, 200)
        self.assertEqual(acc["state"], "disconnected")
        code, _ = self.call("PUT", "/api/v1/settings", {"duplicate_policy": "overwrite"}, token=self.token)
        self.assertEqual(code, 400)
        code, s = self.call("PUT", "/api/v1/settings", {"parallel_uploads": 4}, token=self.token)
        self.assertEqual((code, s["parallel_uploads"]), (200, 4))
        code, _ = self.call("POST", "/api/v1/accounts", {"provider": "local", "username": "/"}, token=self.token)
        self.assertEqual(code, 403)
        code, r = self.call("POST", "/api/v1/sessions/purge", {}, token=self.token)
        self.assertEqual(code, 200)
        self.assertEqual(self.call("GET", "/api/v1/accounts", token=self.token)[1], [])

    def test_rate_limit_after_failures(self):
        from cloudbridge.security import FailureLimiter
        lim = FailureLimiter(max_failures=3)
        for _ in range(3):
            lim.fail("1.2.3.4")
        self.assertTrue(lim.blocked("1.2.3.4"))
        self.assertFalse(lim.blocked("5.6.7.8"))


if __name__ == "__main__":
    unittest.main()
