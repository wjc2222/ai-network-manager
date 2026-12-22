"""Synthetic regression checks for session and profile boundaries."""
import os
import sys
import time
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QPushButton
from PySide6.QtGui import QCloseEvent

from claude_net import checks, speed
from claude_net.inline_panel import InlineHost
from claude_net.session import Session
from claude_net.targets import TARGETS
from test_account_cards import close_window, example_state, open_window


class GuardedWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.enterContext(patch.object(InlineHost, "start", lambda *_: None))
        self.w = w = open_window(example_state())
        w.ask, w.warn = Mock(return_value=True), Mock()
        w.profile_check = Mock(return_value={t.leaf:"已绑定" for t in TARGETS.values()})
        self.original = w.state["selected"]
        self.other = w.state["accounts"][1]["id"]
        self.target = w.preference("target", "desktop")
        w.session = Mock(active=False)
        w.session.is_verified.return_value = True
        w.session.window_snapshot.return_value = frozenset({(33, 5)})
        w.goto(0)

    def tearDown(self):
        self.w.route_token = self.w.pending_account = None
        self.w.mode = "idle"
        self.w.session.active = False
        close_window(self.w)

    def live(self):
        w = self.w
        w.session.active = True
        w.route_token, w.exit_generation, w.port = object(), 4, 52115
        w.mode, w.account_id, w.actual = "up", self.original, "1.1.1.1"
        w.on_event("app", dict(which=self.target, generation=4, instance=object()))
        return w

    def run_dialog(self, change=None, enabled=True):
        def review(dialog):
            b = dialog.findChild(QPushButton, "confirmIdentity")
            self.assertEqual(b.isEnabled(), enabled)
            if change:
                change()
            b.click()
            return dialog.result()
        with patch.object(QDialog, "exec", review):
            self.w.login_review()

    def test_login_requires_current_visible_window_and_bound_directory(self):
        w = self.w
        self.run_dialog(enabled=False)
        self.live()
        w.session.window_snapshot.return_value = False
        self.run_dialog(enabled=False)
        w.session.window_snapshot.return_value = frozenset({(33, 5)})
        before = repr(w.store.state)
        self.run_dialog()
        self.assertTrue(w.identity_reviewed(self.target))
        self.assertEqual(w.scroll.widget().findChild(QPushButton, "loginReview").text(), "本人已核对")
        self.run_dialog()
        self.assertFalse(w.reviewed_logins)
        self.run_dialog()
        w.session.window_snapshot.return_value = frozenset({(33, 6)})
        w.refresh_observation()
        self.assertFalse(w.reviewed_logins)
        self.run_dialog(lambda: w.profile_check.return_value.clear())
        self.assertFalse(w.reviewed_logins)
        self.assertEqual(before, repr(w.store.state))

    def test_stale_dialog_after_reopen_or_disconnect_cannot_mark_identity(self):
        w = self.live()
        self.run_dialog(lambda:w.on_event("app", dict(which=self.target, generation=4, instance=object())))
        self.assertFalse(w.reviewed_logins)
        self.run_dialog()
        w.on_event("app_closed", dict(which=self.target,generation=4))
        self.assertFalse(w.reviewed_logins)
        w.on_event("app", dict(which=self.target,generation=4))
        self.run_dialog(lambda:w.on_event("lost", dict(message="offline")))
        self.assertFalse(w.reviewed_logins)
        self.assertFalse(w.window_instances)
        self.assertIsNone(w.exit_generation)

    def test_socket_freshness_and_old_generation(self):
        w = self.live()
        w.goto(2)
        w.on_event("sockets",dict(summary="样本",stamp=time.monotonic()-25,generation=4))
        field = w.scroll.widget().findChild(QLabel,"socketHealth")
        self.assertEqual(field.text(),"采样已过期")
        w.on_event("socket_tick",dict(stamp=time.monotonic(),generation=3))
        w.on_event("app_closed",dict(which=self.target,generation=3))
        self.assertEqual(field.text(),"采样已过期")
        self.assertIn(self.target,w.app_open)
        w.on_event("socket_tick",dict(stamp=time.monotonic(),generation=4))
        self.assertEqual(field.text(),"样本")
        w.on_event("lost",dict(message="offline"))
        self.assertEqual(w.socket_status(),"未采样")

    def test_modal_guard_on_launch_and_switch(self):
        w = self.live()
        def reconnect(*_):
            w.exit_generation += 1
            return True
        w.ask.side_effect = reconnect
        w.start("webrtc" if sys.platform == "darwin" else "desktop")
        w.switch(self.other)
        w.session.request.assert_not_called()
        w.session.stop.assert_not_called()
        self.assertFalse(w.confirmed)
        self.assertEqual(w.state["selected"], self.original)
        w.ask.side_effect = None
        if sys.platform == "darwin":
            for key in ("desktop", "antigravity"):
                w.start(key)
                w.session.request.assert_not_called()
                self.assertIn("Mac", w.warn.call_args.args[0])
            w.start("browser")
            w.session.request.assert_called_with("browser", generation=6)
            return
        for key in ("desktop", "antigravity", "desktop"):
            w.start(key)
            w.session.request.assert_called_with(key,generation=6)
        self.assertEqual(w.ask.call_count,4)
        self.assertIn("Google",w.ask.call_args.args[0])

    def test_stop_while_worker_ended_never_locks_gui(self):
        w = self.live()
        def end(*_):
            w.session.active = False
            w.receive_route("ended",(w.route_token,self.original,{}))
            return True
        w.ask.side_effect = end
        w.stop_line()
        self.assertEqual(w.mode,"idle")
        w.session.stop.assert_not_called()
        w.switch(self.other)
        self.assertEqual(w.state["selected"],self.other)

    def test_cancelled_exit_does_not_suppress_completed_task(self):
        w = self.live()
        w.busy = w.force_exit = w.testing_env = True
        token = w.task_token = object()
        done = Mock()
        def finish(*_):
            w.on_task((token,self.original,done),(True,"ok"))
            return False
        w.ask.side_effect = finish
        e = QCloseEvent()
        w.closeEvent(e)
        self.assertFalse(e.isAccepted())
        self.assertFalse(w.busy)
        self.assertIsNone(w._held_task)
        done.assert_called_once_with("ok")

    @unittest.skipIf(sys.platform == "darwin", "No embedded Win32 renderer on Mac")
    def test_unconfirmed_inline_blocks_navigation_switch_save_and_exit(self):
        w = self.w
        w.goto(8)
        old = w.scroll.widget()
        host = w.inline_host
        with patch.object(host, "shutdown",return_value=False):
            w.goto(0)
            self.assertIs(w.scroll.widget(),old)
            self.assertIs(w.inline_host,host)
            w.draw()
            self.assertEqual(len(old.findChildren(QPushButton,"retryInline")),1)
            w.switch(self.other)
            self.assertFalse(w.save(lambda d:d.update(selected=self.other)))
            self.assertEqual(w.state["selected"],self.original)
            w.start("verify")
            w.session.start.assert_not_called()
            e = QCloseEvent()
            w.closeEvent(e)
            self.assertFalse(e.isAccepted())
            self.assertFalse(w.closing)
        old.findChild(QPushButton,"retryInline").click()
        self.assertIsNone(w.inline_host)
        self.assertFalse(w.inline_blocked)
        self.assertEqual(w.state["selected"],self.original)
        w.switch(self.other)
        self.assertEqual(w.state["selected"],self.other)

    def test_no_old_speed_or_env_result_after_worker_revokes_route(self):
        w = self.live()
        with patch.object(w, "task") as task:
            w.test_speed()
            _, done = task.call_args.args
            w.session.is_verified.return_value = False
            done({"speed": 45})
            self.assertFalse(w.speed_result)
            w.session.is_verified.return_value = True
            w.run_env()
            _, done = task.call_args.args
            w.session.is_verified.return_value = False
            done([{"name":"old"}])
            self.assertFalse(w.last_env)


class WorkerGuards(unittest.TestCase):
    def test_snapshot_matches_live_instance_worker_and_owner(self):
        session = Session(Mock())
        session._active = True
        session._generation = 3
        session._verified_core = Mock(port=52001)
        token, handle = object(), Mock()
        handle.visible_windows.return_value = frozenset({(55,6)})
        session._live_windows["browser"] = (token,handle)
        self.assertFalse(session.is_verified(True,52001))
        self.assertFalse(session.is_verified(3,52002))
        self.assertFalse(session.window_snapshot(3,52001,"browser",object()))
        self.assertEqual(session.window_snapshot(3,52001,"browser",token),frozenset({(55,6)}))
        def revoke():
            session._withdraw()
            return frozenset({(55,6)})
        handle.visible_windows.side_effect = revoke
        self.assertFalse(session.window_snapshot(3,52001,"browser",token))
        self.assertFalse(session.is_verified(3,52001))

    def test_reuse_after_owner_lookup_never_starts_measurements(self):
        cancel = Mock()
        cancel.is_set.return_value = False
        with patch.object(speed,"_owner",return_value=(22,123)), patch.object(speed,"_sample") as sample:
            speed.measure(52001,cancel,current=lambda:False)
            sample.assert_not_called()
        with (patch.object(checks,"_owner",return_value=(22,123)),patch.object(checks,"_doh") as doh,
              patch.object(checks,"_core"),patch.object(checks,"_system"),
              patch.object(checks,"_tun"),patch.object(checks,"_claude")):
            rows=checks.run_checks(52001,current=lambda:False)
            by_name={row["name"]:row["status"] for row in rows}
            self.assertEqual(by_name["专用端口"],"fail")
            self.assertEqual(by_name["DoH 解析"],"unknown")
            doh.assert_not_called()
