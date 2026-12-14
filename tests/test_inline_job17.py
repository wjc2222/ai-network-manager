"""Offline tests of private renderer jobs and diagnostic route pinning."""
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QWidget

from claude_net import webcheck
from claude_net.inline_job import JOB_ENV, OWNER_ENV, InlineJob, owner_key
from claude_net.inline_panel import InlineHost


@unittest.skipUnless(os.name == "nt", "Windows job objects")
class WindowsJobs(unittest.TestCase):
    def test_renderer_exit_leaves_grandchild_accounted_for_until_job_stops(self):
        import win32api, win32con, win32event
        job = InlineJob()
        self.addCleanup(job.finish)
        program = """
import os, subprocess, sys
from claude_net.inline_job import JOB_ENV, join_job
join_job(os.environ.pop(JOB_ENV), os.getppid())
child = subprocess.Popen([sys.executable, "-I", "-B", "-c", "import time; time.sleep(15)"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
print(child.pid)
"""
        result = subprocess.run(
            [sys.executable, "-B", "-c", program], cwd=Path(__file__).resolve().parents[1],
            env={**os.environ, JOB_ENV: job.name}, capture_output=True, check=True, timeout=10)
        process = win32api.OpenProcess(win32con.SYNCHRONIZE, False, int(result.stdout))
        self.addCleanup(process.Close)
        self.assertEqual(job.active(), 1)
        self.assertTrue(job.finish())
        self.assertEqual(win32event.WaitForSingleObject(process, 2000), win32event.WAIT_OBJECT_0)
        self.assertIsNone(job.handle)

    def test_collision_never_reconfigures_an_existing_job(self):
        import win32job
        with patch("claude_net.inline_job.secrets.token_hex", return_value="f" * 32):
            original = InlineJob()
            self.addCleanup(original.finish)
            with patch.object(win32job, "SetInformationJobObject") as configure, \
                    patch.object(win32job, "TerminateJobObject") as terminate:
                with self.assertRaises(FileExistsError):
                    InlineJob()
                configure.assert_not_called()
                terminate.assert_not_called()
            self.assertEqual(original.active(), 0)

    def test_unconfirmed_job_must_keep_handle_for_retry(self):
        job = InlineJob()
        self.addCleanup(job.finish)
        handle = job.handle
        with patch.object(job, "active", return_value=1), \
                patch("win32job.TerminateJobObject") as terminate, \
                patch("claude_net.inline_job.time") as clock:
            clock.monotonic.side_effect = [0, 2]
            self.assertFalse(job.finish())
            terminate.assert_called_once_with(handle, 1)
        self.assertIs(job.handle, handle)
        self.assertTrue(job.finish())


class RendererGuard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.win = QWidget()
        self.addCleanup(self.win.deleteLater)
        self.host = InlineHost(2, 43123, self.win, current=Mock(return_value=True))
        self.host.timer.stop()

    def test_refresh_and_shutdown_block_while_job_is_unconfirmed(self):
        job = self.host._job = Mock()
        job.finish.side_effect = [False, OSError(), True]
        with patch("claude_net.inline_panel.QApplication.platformName", return_value="windows"), \
                patch.object(self.host.proc, "start") as start:
            self.host.start()
            start.assert_not_called()
        self.assertFalse(self.host.shutdown())
        self.assertIs(self.host._job, job)
        self.assertTrue(self.host.shutdown())
        self.assertIsNone(self.host._job)

    def test_snapshot_then_generation_recheck_before_spawning(self):
        identity = (345, 1720000000.125)
        with patch("claude_net.inline_panel.QApplication.platformName", return_value="windows"), \
                patch("claude_net.checks._owner", return_value=identity) as owner, \
                patch("claude_net.inline_panel.InlineJob") as create, \
                patch.object(self.host.proc, "start") as start:
            self.host.current.side_effect = [True, False, True, True]
            self.host.start()
            owner.assert_called_once_with(43123)
            create.assert_not_called()
            start.assert_not_called()
            create.return_value.name = "test-job"
            self.host.start()
            start.assert_called_once()
            env = self.host.proc.processEnvironment()
            self.assertEqual(env.value(JOB_ENV), "test-job")
            self.assertEqual(env.value(OWNER_ENV), owner_key(identity))

    def test_managed_route_requires_matching_pid_and_creation_time_before_configure(self):
        with patch("PySide6.QtCore.QCoreApplication.instance", return_value=None), \
                patch.object(webcheck, "_parent_window", return_value=True), \
                patch("claude_net.inline_job.join_job") as join, \
                patch.object(webcheck, "_owner", return_value=(345, 1.25)), \
                patch.object(webcheck, "_configure", side_effect=ValueError()) as configure:
            for expected in (None, (346, 1.25), (345, 1.26), (345, 1.25)):
                with self.subTest(expected=expected), patch.dict(os.environ, {JOB_ENV: "test-job"}):
                    os.environ.pop(OWNER_ENV, None)
                    if expected is not None:
                        os.environ[OWNER_ENV] = owner_key(expected)
                    configure.reset_mock()
                    self.assertEqual(webcheck.run_inline(43123, 2, 99), 3)
                    join.assert_called_with("test-job", os.getppid())
                    self.assertEqual(configure.called, expected == (345, 1.25))
                    self.assertNotIn(JOB_ENV, os.environ)
                    self.assertNotIn(OWNER_ENV, os.environ)

    def test_direct_job_assignment_failure_prevents_configuration(self):
        with patch("PySide6.QtCore.QCoreApplication.instance", return_value=None), \
                patch.object(webcheck, "_parent_window", return_value=True), \
                patch("claude_net.inline_job.join_job", side_effect=OSError()), \
                patch.object(webcheck, "_configure_direct") as configure, \
                patch.dict(os.environ, {JOB_ENV: "test-job"}):
            self.assertEqual(webcheck.run_inline(0, webcheck._DIRECT_SITE, 99), 3)
            configure.assert_not_called()
