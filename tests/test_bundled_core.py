"""Windows-only synthetic files. No installed core, external probes or real launches."""
import hashlib
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from claude_net import bundled_core as bundle, checks, engine


@unittest.skipUnless(os.name == "nt", "requires Windows file sharing semantics")
class BundledCore(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name) / "测试 安装"
        self.path = self.base / "core" / "mihomo.exe"
        self.path.parent.mkdir(parents=True)
        self.original = b"synthetic executable"
        self.path.write_bytes(self.original)
        self.enterContext(patch.object(sys, "executable", str(self.base / "app.exe")))
        self.enterContext(patch.object(sys, "frozen", True, create=True))
        self.enterContext(patch.object(bundle, "MIHOMO_SHA256", hashlib.sha256(self.original).hexdigest()))
        self.enterContext(patch.object(bundle, "_verified", None))
        self.verge = self.enterContext(patch.object(engine, "_verge_core"))

    def make_engine(self):
        node = {"type": "http", "server": "proxy.example.com", "port": 8080}
        return engine.Engine(self.path, node, None, "", route="subscription")

    def test_frozen_missing_or_modified_never_uses_external_core(self):
        self.assertEqual(engine.find_core(), self.path)
        self.assertEqual(engine.core_label(), "内置 Mihomo " + bundle.MIHOMO_VERSION)
        self.path.write_bytes(b"modified")
        with patch.object(checks.subprocess, "run") as run:
            with self.assertRaisesRegex(engine.EngineError, "SHA-256"):
                checks._core()
            run.assert_not_called()
        self.path.unlink()
        with self.assertRaisesRegex(engine.EngineError, "缺少内置"):
            engine.core_label()
        self.verge.assert_not_called()

    def test_source_prefers_bundle_and_falls_back_only_when_absent(self):
        sys.frozen = False
        self.enterContext(patch.object(engine, "__file__", str(self.base / "claude_net" / "engine.py")))
        self.assertEqual(engine.find_core(), self.path)
        self.path.write_bytes(b"modified")
        with self.assertRaisesRegex(engine.EngineError, "SHA-256"):
            engine.find_core()
        self.verge.assert_not_called()
        outside = self.base / "verge-mihomo.exe"
        self.path.rename(outside)
        self.verge.return_value = outside
        self.assertEqual(engine.core_label(), "外部 Clash Verge 内核")

    def test_junction_and_hardlink_cannot_redirect_even_to_matching_file(self):
        import _winapi
        outside = self.base / "other"
        self.path.parent.rename(outside)
        _winapi.CreateJunction(str(outside), str(self.path.parent))
        with self.assertRaisesRegex(engine.EngineError, "重定向"):
            engine.find_core()
        self.path.parent.rmdir()
        self.path.parent.mkdir()
        self.path.hardlink_to(outside / "mihomo.exe")
        with self.assertRaisesRegex(engine.EngineError, "链接"):
            engine.find_core()
        self.verge.assert_not_called()

    def test_owner_cache_does_not_authorize_execution(self):
        with patch.object(bundle, "_sha256", wraps=bundle._sha256) as digest:
            instance = self.make_engine()
            for _ in range(3):
                self.assertEqual(engine.find_core(for_owner=True), self.path)
            self.assertEqual(digest.call_count, 1)
            previous = self.path.stat()
            self.path.write_bytes(b"x" * len(self.original))
            os.utime(self.path, ns=(previous.st_atime_ns, previous.st_mtime_ns))
            with patch.object(engine.subprocess, "Popen") as launch:
                with self.assertRaisesRegex(engine.EngineError, "SHA-256"):
                    instance.start()
                with self.assertRaisesRegex(engine.EngineError, "SHA-256"):
                    checks._core()
                launch.assert_not_called()
            self.assertEqual(digest.call_count, 3)
            self.assertIsNone(instance._home)
            self.assertIsNone(instance._job)

    def test_file_and_directory_locked_through_version_and_start(self):
        locked_calls = []

        def locked(args, **kwargs):
            self.assertEqual(args[0], str(self.path))
            with self.assertRaises(PermissionError):
                self.path.write_bytes(b"replacement")
            with self.assertRaises(PermissionError):
                self.path.rename(self.base / "swap.exe")
            with self.assertRaises(PermissionError):
                self.path.parent.rename(self.base / "swap")
            locked_calls.append(args[1])
            if args[1] == "-v":
                return SimpleNamespace(returncode=0, stdout=b"Mihomo Meta v1.19.33 windows amd64")
            raise OSError("synthetic process failure")

        with patch.object(checks.subprocess, "run", side_effect=locked):
            self.assertEqual(checks._core()[0], "ok")
        with patch.object(engine.subprocess, "Popen", side_effect=locked) as launch:
            with self.assertRaisesRegex(engine.EngineError, "启动隔离内核失败"):
                self.make_engine().start()
            launch.assert_called_once()
        self.assertEqual(locked_calls, ["-v", "-d"])
        self.path.write_bytes(b"unlocked")

    def test_directory_writer_coexists_but_open_file_writer_blocks_launch(self):
        import win32con as wc
        import win32file as wf

        share = wc.FILE_SHARE_READ | wc.FILE_SHARE_WRITE | wc.FILE_SHARE_DELETE
        directory = wf.CreateFile(str(self.base), wc.GENERIC_WRITE, share, None,
                                  wc.OPEN_EXISTING, wf.FILE_FLAG_BACKUP_SEMANTICS, None)
        self.addCleanup(directory.Close)
        self.assertEqual(engine.find_core(), self.path)
        with self.path.open("r+b"), patch.object(checks.subprocess, "run") as run:
            with self.assertRaisesRegex(engine.EngineError, "锁定"):
                checks._core()
            run.assert_not_called()

    def test_wrong_reported_version_and_safe_diagnostic(self):
        result = SimpleNamespace(returncode=0, stdout=b"Mihomo Meta v1.0.0 SECRET")
        with patch.object(checks.subprocess, "run", return_value=result):
            status, detail = checks._core()
            self.assertEqual(status, "fail")
            self.assertNotIn("SECRET", detail)
        self.path.write_bytes(b"modified")
        with patch.object(checks, "_claude"), patch.object(checks, "_system"), patch.object(checks, "_tun"):
            row = checks.run_checks()[1]
        self.assertEqual(row["status"], "fail")
        self.assertIn("SHA-256", row["detail"])
        self.assertNotIn(str(self.base), row["detail"])
