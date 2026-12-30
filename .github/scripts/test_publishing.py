import base64
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import check_registry as registry
import verify_release as release
from test_verify_release import VERSION, tarball


class TestPublishing(unittest.TestCase):
    def setUp(self):
        self.data = tarball()
        self.digest = hashlib.sha256(self.data).hexdigest()
        self.tags = {"next": VERSION, "latest": "0.9.0"}
        self.archive_url = f"{registry.REGISTRY}/@vertaaux/cli/-/cli-{VERSION}.tgz"
        self.meta = {
            "name": release.PACKAGE,
            "version": VERSION,
            "dist": {
                "tarball": self.archive_url,
                "integrity": "sha512-" + base64.b64encode(hashlib.sha512(self.data).digest()).decode(),
            },
        }

    def get(self, url):
        if url == self.archive_url:
            return self.data
        if url == f"{registry.PACKAGE_URL}/{VERSION}":
            return json.dumps(self.meta).encode()
        self.assertEqual(url, "https://registry.npmjs.org/-/package/@vertaaux%2fcli/dist-tags")
        return json.dumps(self.tags).encode()

    def test_only_verified_bytes_are_staged(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "cli.tgz"
            with patch.object(release, "verify_release", return_value=self.data) as verify:
                result = release.prepare("7", VERSION, self.digest, path)
                verify.assert_called_once_with("7", VERSION, self.digest)
                self.assertEqual(path.read_bytes(), self.data)
                self.assertEqual(result, self.digest)
                with self.assertRaises(FileExistsError):
                    release.prepare("7", VERSION, self.digest, path)

    def test_failed_recheck_does_not_stage(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "cli.tgz"
            with patch.object(release, "verify_release", side_effect=ValueError("changed")):
                with self.assertRaises(ValueError):
                    release.prepare("7", VERSION, self.digest, path)
            self.assertFalse(path.exists())

    def test_verify_only_records_digest(self):
        with patch.object(release, "verify_release", return_value=self.data):
            self.assertEqual(release.prepare("7", VERSION, self.digest), self.digest)

    def test_exact_published_bytes(self):
        with patch.object(registry, "download", side_effect=self.get):
            self.assertEqual(registry.fetch_verified(VERSION, self.digest), self.data)

    def test_wrong_version_or_registry_url(self):
        for target, change in [(self.meta, {"version": "0.8.0"}),
                               (self.meta, {"name": "another-package"}),
                               (self.meta["dist"], {"tarball": "https://example.invalid/cli.tgz"})]:
            with self.subTest(change=change), patch.dict(target, change):
                with patch.object(registry, "download", side_effect=self.get), self.assertRaises(ValueError):
                    registry.fetch_verified(VERSION, self.digest)

    def test_registry_integrity_and_review_are_separate_checks(self):
        with patch.object(registry, "download", side_effect=self.get):
            with self.assertRaisesRegex(ValueError, "checksum"):
                registry.fetch_verified(VERSION, "a" * 64)
            self.meta["dist"]["integrity"] = "sha512-other"
            with self.assertRaisesRegex(ValueError, "integrity"):
                registry.fetch_verified(VERSION, self.digest)

    def test_rejects_unexpected_promotion(self):
        self.tags["latest"] = VERSION
        with patch.object(registry, "download", side_effect=self.get), self.assertRaisesRegex(ValueError, "latest"):
            registry.fetch_verified(VERSION, self.digest)

    @patch.object(registry.time, "sleep")
    def test_waits_for_registry_visibility(self, sleep):
        missing = HTTPError("https://registry.npmjs.org", 404, "not yet", {}, None)
        with patch.object(registry, "download", side_effect=[
            missing, json.dumps(self.meta).encode(), json.dumps(self.tags).encode(), self.data
        ]):
            self.assertEqual(registry.fetch_verified(VERSION, self.digest), self.data)
        sleep.assert_called_once_with(5)

    @patch.object(registry.time, "sleep")
    def test_missing_tag_stops_after_bounded_wait(self, sleep):
        self.tags["next"] = "0.8.0"
        with patch.object(registry, "download", side_effect=self.get), self.assertRaisesRegex(ValueError, "next"):
            registry.fetch_verified(VERSION, self.digest)
        self.assertEqual(sleep.call_count, 11)

    def test_install_uses_reviewed_tarball_and_checks_version(self):
        def install(command, *, cwd, **options):
            self.assertIn("--ignore-scripts", command)
            self.assertIn("--engine-strict", command)
            self.assertEqual(command[-1], "./cli.tgz")
            self.assertEqual((cwd / "cli.tgz").read_bytes(), self.data)

        with patch.object(registry.subprocess, "run", side_effect=install):
            with patch.object(registry.subprocess, "check_output", return_value="0.8.0\n"):
                with self.assertRaisesRegex(ValueError, "different version"):
                    registry.check_install(self.data, VERSION)
