"""Local, synthetic macOS browser sessions. No installed browser is launched."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import psutil

from claude_net import desktop

if sys.platform == "darwin":
    from claude_net import mac_browser


@unittest.skipUnless(sys.platform == "darwin", "macOS process and profile isolation")
class MacBrowserTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("claude_net.mac_vault._key", return_value=b"t" * 32))
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "test profiles"
        self.path = self.root / ("a" * 32) / "browser"
        self.port = 30123

    def test_browser_path_and_vendor_requirement(self):
        name = "Google Chrome"
        bundle = self.root / "Applications" / (name + ".app")
        exe = bundle / "Contents/MacOS" / name
        exe.parent.mkdir(parents=True)
        exe.touch(mode=0o700)
        original = Path.is_file
        with patch.object(Path, "home", return_value=self.root), patch.object(
                Path, "is_file", lambda path: path == exe and original(path)):
            self.assertEqual(desktop.chrome_executable(), exe)
            self.assertEqual(desktop.default_web_target(), "chrome")
            exe.chmod(0o600)
            with self.assertRaises(desktop.DesktopError):
                desktop.chrome_executable()
        with patch("subprocess.run") as run:
            mac_browser._verify(exe, "Chrome")
            cmd = run.call_args.args[0]
            self.assertEqual(cmd[-1], str(bundle))
            self.assertIn('identifier "com.google.Chrome"', cmd[2])
            self.assertIn("EQHXZ8M8AV", cmd[2])
            run.side_effect = subprocess.CalledProcessError(1, "codesign")
            with self.assertRaisesRegex(desktop.DesktopError, "签名"):
                mac_browser._verify(exe, "Edge")

    def test_proxy_policy_or_unknown_listener_blocks_launch_before_profile_creation(self):
        with patch.object(mac_browser, "_forced", return_value=True), patch.object(desktop, "_listener") as listener:
            for kind in ("edge", "chrome"):
                with self.assertRaisesRegex(desktop.DesktopError, "策略"):
                    desktop._run(None, self.path, self.root, self.port, kind)
            listener.assert_not_called()
        with patch("claude_net.checks._owner", side_effect=ValueError), self.assertRaisesRegex(
                desktop.DesktopError, "归属"):
            desktop._listener(self.port)
        self.assertFalse(self.path.exists())

    def test_live_chromium_markers_are_not_followed_or_mistaken_for_replacement(self):
        path = desktop._profile(self.path, self.root, "edge")
        (path / "SingletonCookie").symlink_to("11384938363959095")
        (path / "RunningChromeVersion").symlink_to("150.0.201.43:12345")
        (path / "SingletonSocket").symlink_to(
            Path(os.confstr(65537)) / "com.microsoft.edgemac.test" / "SingletonSocket")
        lock = path / "SingletonLock"
        lock.symlink_to(f"test-host-{os.getpid()}")
        self.assertEqual(desktop.profile_status(path.parent, self.root)["browser"], "已绑定")
        with self.assertRaisesRegex(desktop.DesktopError, "已有浏览器"):
            desktop._profile(path, self.root, "edge")
        lock.unlink()
        self.assertEqual(desktop._profile(path, self.root, "edge"), path)
        (path / "SingletonCookie").unlink()
        (path / "SingletonCookie").symlink_to("../../private")
        with self.assertRaises(desktop.DesktopError):
            desktop._profile(path, self.root, "edge")

    def _fixture(self, code):
        path = desktop._profile(self.path, self.root, "edge")
        args, env = desktop._params(path, self.port, "edge")
        self.assertIn(f"--user-data-dir={path}", args)
        self.assertIn(f"--proxy-server=http://127.0.0.1:{self.port}", args)
        self.assertEqual(env["HOME"], str(path / ".cnm-home"))
        self.assertEqual(env["http_proxy"], env["HTTPS_PROXY"])
        with patch.object(mac_browser, "_verify"):
            app = desktop._spawn_pinned(Path(sys.executable),
                                        ["-I", "-B", "-c", code, str(path), str(self.port)],
                                        env, "edge", path, self.root)
        self.addCleanup(app.stop)
        return app

    def test_dedicated_group_loopback_evidence_lock_shutdown_and_reopen(self):
        listener = self.enterContext(socket.socket())
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        self.port = listener.getsockname()[1]
        code = """
import os, pathlib, socket, subprocess, sys, time
child = subprocess.Popen([sys.executable, "-I", "-c", "import time;time.sleep(60)"])
pathlib.Path(sys.argv[1], "Local State").write_text(str(child.pid))
s = socket.create_connection(("127.0.0.1", int(sys.argv[2])))
time.sleep(60)
"""
        for _ in range(2):
            since = time.time()
            app = self._fixture(code)
            desktop._evidence(app, self.port, since)
            self.assertTrue(app.profile_observed and app.proxy_observed)
            self.assertTrue(app.is_running())
            self.assertNotIn(os.getpid(), app.pids())
            child = int((self.path / "Local State").read_text())
            self.assertEqual(app.pids(), {app.pid, child})
            self.assertEqual(os.getpgid(child), app.pid)
            self.assertNotEqual(os.getpgrp(), app.pid)
            with self.assertRaisesRegex(desktop.DesktopError, "正在使用"):
                self._fixture("pass")
            temp = Path(app._temp.name)
            self.assertEqual(temp.stat().st_mode & 0o777, 0o700)
            desktop.stop(app)
            self.assertFalse(temp.exists())
            self.assertFalse(app.is_running())
            self.assertFalse(app.pids())
            self.assertFalse(psutil.pid_exists(app.pid))
            desktop.ensure_stopped()

    def test_companion_stops_group_on_pipe_eof(self):
        app = self._fixture("import time; time.sleep(60)")
        app._watch.stdin.close()
        app._process.wait(timeout=6)
        app._watch.wait(timeout=6)
        self.assertFalse(app.is_running())
        desktop.ensure_stopped()

    def test_fail_closed_if_connection_read_fails(self):
        app = self._fixture("import time; time.sleep(60)")
        with patch.object(psutil.Process, "net_connections", side_effect=psutil.AccessDenied):
            with self.assertRaisesRegex(desktop.DesktopError, "网络连接"):
                desktop._evidence(app, self.port, time.time())
        app._close(False)
        desktop.ensure_stopped()
