"""macOS release pins, installation layout and unprivileged process checks."""
import gzip
import hashlib
import os
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch

from claude_net import bundled_core, checks, engine
from scripts import prepare_core


@unittest.skipUnless(sys.platform == "darwin", "macOS application bundle")
class MacCoreTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        contents = root / "测试 应用.app" / "Contents"
        self.path = contents / "Resources" / "core" / "mihomo"
        self.path.parent.mkdir(parents=True)
        self.payload = b"synthetic Mach-O fixture"
        self.path.write_bytes(self.payload)
        self.path.chmod(0o755)
        self.enterContext(patch.object(sys, "executable", str(contents / "MacOS" / "Main")))
        self.enterContext(patch.object(sys, "frozen", True, create=True))
        self.enterContext(patch.object(bundled_core, "_verified", None))
        self.enterContext(patch.object(bundled_core, "MACOS_MIHOMO_SHA256",
                                       hashlib.sha256(self.payload).hexdigest()))

    def test_no_external_fallback_or_execution_from_cached_digest(self):
        self.assertEqual(engine.find_core(), self.path)
        self.assertEqual(engine.find_core(for_owner=True), self.path)
        self.assertEqual(engine.core_label(), "内置 Mihomo " + bundled_core.MIHOMO_VERSION)
        self.path.write_bytes(b"x" * len(self.payload))
        with patch.object(checks.subprocess, "run") as run:
            with self.assertRaisesRegex(engine.EngineError, "SHA-256"):
                checks._core()
            run.assert_not_called()
        self.path.unlink()
        with self.assertRaisesRegex(engine.EngineError, "缺少内置"):
            engine.find_core()

    def test_refuse_redirects_hard_links_and_changes_during_launch(self):
        outside = self.path.with_name("outside")
        self.path.rename(outside)
        self.path.symlink_to(outside)
        with self.assertRaises(engine.EngineError):
            engine.find_core()
        self.path.unlink()
        self.path.hardlink_to(outside)
        with self.assertRaises(engine.EngineError):
            engine.find_core()
        outside.unlink()
        with self.assertRaises(engine.EngineError), engine.verified_core():
            self.path.rename(outside)
            self.path.write_bytes(self.payload)
            self.path.chmod(0o755)

    def test_only_the_approved_archive_and_executable_are_installed(self):
        self.path.unlink()
        archive = self.path.with_suffix(".gz")
        archive.write_bytes(gzip.compress(self.payload))
        with self.assertRaisesRegex(ValueError, "archive SHA-256"):
            prepare_core.prepare(archive, self.path, macos=True)
        self.assertFalse(self.path.exists())
        self.enterContext(patch.object(prepare_core, "MACOS_ARCHIVE_SHA256",
                                       hashlib.sha256(archive.read_bytes()).hexdigest()))
        with self.assertRaisesRegex(ValueError, "executable SHA-256"):
            prepare_core.prepare(archive, self.path, macos=True)
        self.assertFalse(self.path.exists())
        self.enterContext(patch.object(prepare_core, "MACOS_MIHOMO_SHA256",
                                       hashlib.sha256(self.payload).hexdigest()))
        prepare_core.prepare(archive, self.path, macos=True)
        with patch("urllib.request.urlopen", side_effect=AssertionError):
            prepare_core.prepare(None, self.path, macos=True)
        self.assertTrue(os.access(self.path, os.X_OK))
        self.assertEqual(self.path.read_bytes(), self.payload)

    def test_reject_unrelated_local_listener_without_global_socket_scan(self):
        with socket.socket() as listener, patch("psutil.net_connections", side_effect=AssertionError):
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            port = listener.getsockname()[1]
            with self.assertRaises(ValueError):
                checks._owner(port)
