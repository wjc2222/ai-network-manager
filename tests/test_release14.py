"""Cross-feature regressions with an in-memory store and a simulated route core."""
import os
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QSystemTrayIcon

from claude_net.engine import EngineError
from claude_net.model import fingerprint, read_state, replace_subscription
from claude_net.proxy_pages import PendingCore
from claude_net.reminders import ReminderCenter
from claude_net.session import Session
from test_account_cards import close_window, example_state, open_window, visible_cards


class Release14(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.enterContext(patch.object(QSystemTrayIcon, "isSystemTrayAvailable", return_value=False))
        self.w = open_window(example_state())
        self.addCleanup(close_window, self.w)
        self.enterContext(patch.object(self.w, "usable_profile", return_value=True))
        self.core = Mock()
        self.core.verify.return_value = dict(ip="1.1.1.1", probes=["a", "b"], latency_ms=124)
        self.enterContext(patch("claude_net.window.Session", lambda emit: Session(
            emit, core=lambda *args, **kwargs: self.core, locate=lambda: "fixture",
            apps=SimpleNamespace(DesktopError=RuntimeError))))

    def current_card(self):
        return next(tile for tile in visible_cards(self.w) if tile.current)

    def probe(self):
        self.current_card().findChild(QPushButton, "cardCheckExit").click()
        self.w.session.thread.join(3)
        self.app.processEvents()
        self.assertFalse(self.w.session.active)
        self.assertIsNone(self.w.route_token)

    def rename_current(self, during_edit=None):
        def rename():
            dialog = self.app.activeModalWidget()
            try:
                dialog.name.setText("改名后")
                if during_edit:
                    during_edit()
                dialog.submit()
            finally:
                if dialog.isVisible():
                    dialog.reject()

        QTimer.singleShot(0, rename)
        self.current_card().findChild(QPushButton, "cardConfigure").click()

    def test_reminder_save_then_card_probe_and_rename_keep_latest_metadata(self):
        w = self.w
        center = ReminderCenter(w)
        center.days.setValue(30)
        center.submit()
        self.app.processEvents()
        self.assertEqual(self.current_card().member_strip.property("expiryState"), "soon")
        # A save can replace all account dictionaries while the card stays mounted.
        self.assertTrue(w.save(lambda state: state["accounts"][0].update(tags=["研发"])))
        self.probe()
        before = read_state(w.store)["accounts"][0]
        self.assertEqual(before["exit_check"]["result"], "passed")
        self.assertEqual(before["route_samples"][0]["latency_ms"], 124)

        self.rename_current()
        saved = read_state(w.store)
        self.assertEqual(saved["reminders"]["days"], 30)
        self.assertEqual(saved["accounts"][0]["name"], "改名后")
        for field in ("tags", "route_samples", "exit_check"):
            self.assertEqual(saved["accounts"][0][field], before[field])

    def test_zero_days_marks_future_instant_today_and_switches_at_expiry(self):
        w = self.w
        now = datetime(2032, 5, 12, 9)
        end = now + timedelta(hours=6)
        w.state["reminders"] = {"days": 0}
        w.selected()["service_times"]["claude"]["expiry"] = int(end.timestamp())
        tile = self.current_card()
        with patch("claude_net.account_tile.datetime", wraps=datetime) as clock:
            for instant, stage, color in ((now, "today", "soon"), (end, "expired", "past")):
                clock.now.return_value = instant
                w.reminders.refresh(instant)
                tile.update_times()
                item = next(x for x in w.reminders.records if x.owner == tile.owner and x.product == "claude")
                self.assertEqual(item.stage, stage)
                self.assertEqual(tile.member_strip.property("expiryState"), color)

    def test_subscription_aliases_and_duplicates_keep_history_but_new_candidate_affects_auto(self):
        state = self.w.state
        sub = state["subscriptions"][0]
        node = sub["nodes"][0]
        fixed, auto = state["accounts"][:2]
        fixed["front"] = fingerprint(node)
        record = dict(at=1797000000, result="passed")
        samples = [dict(record, latency_ms=200)]
        for account in (fixed, auto):
            account.update(exit_check=record.copy(), route_samples=list(samples))
        aliases = [dict(node, name=name) for name in ("别名", "重复节点")]
        replace_subscription(state, sub["id"], aliases)
        for account in (fixed, auto):
            self.assertEqual(account["route_samples"], samples)
            self.assertEqual(account["exit_check"], record)
        replace_subscription(state, sub["id"], [*aliases, dict(node, port=81)])
        self.assertEqual(fixed["route_samples"], samples)
        self.assertEqual(fixed["exit_check"], record)
        self.assertNotIn("route_samples", auto)
        self.assertNotIn("exit_check", auto)

    def test_core_start_failure_is_interrupted_but_failed_verification_is_a_sample(self):
        self.core.start.side_effect = EngineError("fixture unavailable")
        self.probe()
        self.core.start.assert_called_once()
        self.core.verify.assert_not_called()
        saved = read_state(self.w.store)["accounts"][0]
        self.assertEqual(saved["exit_check"]["result"], "interrupted")
        self.assertFalse(saved.get("route_samples"))
        self.core.start.side_effect = None
        self.core.verify.side_effect = EngineError("fixture failed")
        self.probe()
        self.core.verify.assert_called_once()
        saved = read_state(self.w.store)["accounts"][0]
        self.assertEqual([item["result"] for item in saved["route_samples"]], ["failed"])

    def test_auto_recheck_updates_overview_and_close_retries_failed_save(self):
        w = self.w
        w.mode, w.account_id, w.last_check = "up", w.state["selected"], "08:00:00"
        w.goto(1)
        time_label = w.scroll.widget().findChild(QLabel, "overviewCheckTime")
        self.assertEqual(time_label.text(), "08:00:00")
        with patch("claude_net.window.datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime(2032, 5, 12, 8, 1, 2)
            w.on_event("recheck", dict(self.core.verify.return_value, manual=False))
        self.assertEqual(time_label.text(), "08:01:02")
        self.assertEqual(w.route_trend.chart.stats["latency_ms"], 124)
        with patch.object(w.store, "save", side_effect=OSError("fixture")):
            w.on_event("ended", {})
        self.assertIn(w.account_id, w.unsaved_exit_records)
        self.assertTrue(w.close())
        saved = read_state(w.store)["accounts"][0]
        self.assertEqual([item["latency_ms"] for item in saved["route_samples"]], [124])
        self.assertFalse(w.unsaved_exit_records)

    def test_tray_check_cannot_start_session_during_current_account_edit(self):
        w = self.w
        with patch.object(w, "start") as start:
            self.rename_current(w.check_exit)
            self.assertEqual(w.selected()["name"], "改名后")
            start.assert_not_called()
            w.check_exit()
            start.assert_called_once_with("verify")

    def test_both_time_rows_open_the_visible_service_for_the_correct_owner(self):
        w = self.w
        other = visible_cards(w)[1]
        selected = w.state["selected"]
        other.selector.setCurrentIndex(other.selector.findData("gpt"))
        with patch.object(w, "edit_card_times") as edit:
            for field in (other.reset_strip, other.member_strip):
                field.click()
                edit.assert_called_once_with(other.owner, "gpt")
                edit.reset_mock()
        self.assertEqual(w.state["selected"], selected)

    def test_tray_exit_rejects_late_account_save(self):
        w = self.w
        before = w.store.load()
        self.rename_current(w.exit_now)
        self.assertTrue(w.closing)
        self.assertEqual(w.store.load(), before)

    def test_stale_edit_cannot_clear_a_new_route_token(self):
        w = self.w
        before = w.store.load()
        token = object()
        self.addCleanup(setattr, w, "route_token", None)
        with patch.object(w, "warn"):
            self.rename_current(lambda: setattr(w, "route_token", token))
        self.assertIs(w.route_token, token)
        self.assertEqual(w.store.load(), before)

    def test_import_completion_is_held_while_close_question_is_open(self):
        w = self.w
        for discard in (False, True):
            w.busy = True
            w.task_token = object()
            committed = []
            result = (w.task_token, w.state["selected"], committed.append)
            def answer(question):
                w.on_task(result, (True, "finished"))
                self.assertEqual(committed, [])
                return discard
            with patch.object(w, "ask", side_effect=answer):
                self.assertEqual(w.close(), discard)
            self.assertEqual(committed, [] if discard else ["finished"])
            self.assertFalse(w.busy)
            self.assertIsNone(w._held_task)
        self.assertFalse(w.save(lambda d: d.update(privacy=False)))

    def test_pending_proxy_teardown_cannot_be_discarded_before_queued_reply(self):
        w = self.w
        account = w.selected()
        node = w.state["subscriptions"][0]["nodes"][0]
        with patch("claude_net.proxy_pages.measure_route", side_effect=PendingCore(self.core)), \
                patch.object(w, "ask", return_value=True) as ask:
            w._measure_proxy(account["id"], account["sub"], fingerprint(node))
            self.assertTrue(w._proxy_job[2].wait(3))
            self.assertFalse(w.close())
            ask.assert_not_called()
            for _ in range(30):
                self.app.processEvents()
                if w.unclosed_test:
                    break
            self.assertIs(w.unclosed_test, self.core)
            self.assertEqual(w.mode, "stop_failed")
            self.assertFalse(w.close())
            w.retry_test_shutdown()
            self.core.stop.assert_called_once()
            self.assertTrue(w.close())
