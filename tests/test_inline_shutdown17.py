"""Offline renderer lifecycle checks. Never launch a site or read a profile."""
import os
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QProcess, QUrl
from PySide6.QtWidgets import QApplication, QStackedLayout, QWidget

from claude_net.inline_panel import InlineHost, InlinePanels, LinkedSite


class InlineShutdown(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.win = QWidget()
        self.addCleanup(self.win.deleteLater)
        self.addCleanup(self.win.close)
        self.panels = InlinePanels()
        self.host = self.panels.inline_host = InlineHost(1, 9000, self.win)
        self.addCleanup(self.host.timer.stop)
        self.panels.inline_index = 1
        self.proc = self.host.proc = Mock()
        self.proc.state.return_value = QProcess.Running

    def test_no_process_cancels_scheduled_start_and_close_is_idempotent(self):
        self.proc.state.return_value = QProcess.NotRunning
        self.assertIs(self.panels.close_inline(), True)
        self.assertIs(self.panels.close_inline(), True)
        self.assertFalse(self.host.timer.isActive())
        self.host.start()
        self.proc.start.assert_not_called()
        self.proc.write.assert_not_called()
        self.proc.kill.assert_not_called()
        self.assertIsNone(self.panels.inline_host)
        self.assertIsNone(self.panels.inline_index)

    def test_graceful_exit_needs_no_kill(self):
        def finish(_):
            self.proc.state.return_value = QProcess.NotRunning
            return True

        self.proc.waitForFinished.side_effect = finish
        self.assertIs(self.panels.close_inline(), True)
        self.proc.write.assert_called_once_with(b"close\n")
        self.proc.kill.assert_not_called()

    def test_late_exit_after_kill_is_confirmed_even_if_wait_timed_out(self):
        def finish(_):
            self.proc.state.return_value = QProcess.NotRunning
            return False

        self.proc.waitForFinished.side_effect = finish
        with patch("claude_net.inline_panel.time") as clock:
            clock.monotonic.side_effect = [0, 2]
            self.assertIs(self.panels.close_inline(), True)
        self.proc.kill.assert_called_once_with()
        self.proc.waitForFinished.assert_called_once_with(1200)
        self.assertIsNone(self.panels.inline_host)

    def test_timeout_keeps_handle_and_blocks_replacement_until_retry(self):
        self.proc.waitForFinished.return_value = False
        with patch("claude_net.inline_panel.time") as clock:
            clock.monotonic.side_effect = [0, 2]
            self.assertIs(self.panels.close_inline(), False)
        self.assertIs(self.panels.inline_host, self.host)
        self.assertEqual(self.panels.inline_index, 1)
        self.assertTrue(self.host.closed)
        self.host.command(b"refresh")
        self.proc.write.assert_called_once_with(b"close\n")
        self.proc.kill.assert_called_once_with()
        with patch("claude_net.inline_panel.InlineHost") as create:
            self.assertIs(self.panels.render_inline((6, 0, "other", None), self.win), False)
            create.assert_not_called()
        self.proc.state.return_value = QProcess.NotRunning
        self.assertIs(self.panels.close_inline(), True)
        self.assertIsNone(self.panels.inline_host)

    def test_process_errors_and_unconfirmed_shutdown_retain_the_same_host(self):
        self.proc.write.side_effect = OSError("pipe")
        self.assertIs(self.host.shutdown(), False)
        self.assertIs(self.panels.close_inline(), False)
        with patch.object(self.host, "shutdown", side_effect=[RuntimeError(), None]):
            self.assertIs(self.panels.close_inline(), False)
            self.assertIs(self.panels.close_inline(), False)
        self.assertIs(self.panels.inline_host, self.host)
        self.proc.state.return_value = QProcess.NotRunning
        self.assertIs(self.panels.close_inline(), True)

    def test_unconfirmed_guest_blocks_home_relay_and_second_guest(self):
        stack = QStackedLayout(self.win)
        view = QWidget()
        stack.addWidget(view)
        pane = LinkedSite(stack, view)
        pane.offer(QUrl("https://support.example.org/help"))
        pane.open_link()
        guest = pane.host
        guest.timer.stop()
        with patch.object(guest, "shutdown", return_value=False):
            self.assertTrue(pane.handle(b"home"))
            self.assertTrue(pane.handle(b"relay"))
            pane.open_link()
            self.assertIs(pane.host, guest)
            self.assertIs(stack.currentWidget(), pane)
        self.assertFalse(pane.handle(b"home"))
        self.assertIsNone(pane.host)
        self.assertIs(stack.currentWidget(), view)
