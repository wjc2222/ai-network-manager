"""Expiry dates, mock-only remote headers and offscreen reminder workflows."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import os
import unittest
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QDate, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton, QSystemTrayIcon

from claude_net import store
from claude_net.reminders import (ReminderButton, ReminderCenter, ReminderManager,
                                  SubscriptionDateDialog, apply_subscription_expiry,
                                  expiry_records, validate_reminders)
from claude_net.window import load_nodes
from test_account_cards import close_window, example_state, open_window


class ReminderData(unittest.TestCase):
    def test_local_calendar_precision_and_instant_boundaries(self):
        now = datetime(2032, 2, 29, 23, 59, tzinfo=timezone(timedelta(hours=8)))
        values = {"claude": {"expiry": "2032-02-29"}, "gpt": {"expiry": int(now.timestamp())},
                  "antigravity": {"reset": int(now.timestamp())},
                  "gemini": {"expiry": int(now.timestamp()) + 60}}
        data = {"accounts": [{"id": "a", "name": "示例", "service_times": values}],
                "subscriptions": [{"id": "s", "name": "订阅", "expiry": "2032-03-07"}]}
        items = expiry_records(data, now)
        self.assertEqual([(x.product, x.stage) for x in items],
                         [("gpt", "expired"), ("claude", "today"), ("gemini", "soon"), ("", "soon")])
        self.assertEqual(items[2].stamp, "2032-03-01 00:00")
        data["reminders"] = {"days": 0}
        self.assertEqual([x.stage for x in expiry_records(data, now)], ["expired", "today", "later", "later"])
        self.assertEqual(sum(x.stage == "expired" for x in expiry_records(data, now + timedelta(minutes=1))), 3)

    def test_legacy_state_is_unchanged_and_bad_fields_rejected(self):
        state = example_state()
        old = deepcopy(state)
        validate_reminders(state)
        self.assertEqual(state, old)
        for bad in ([], {"days": True}, {"days": -1}, {"days": 91}, {"enabled": "yes"},
                    {"seen": ["token"]}, {"last": "2028-02-30"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_reminders({**state, "reminders": bad})
        for bad in (True, 0, "2028-02-30", "20240301", None, {}, 4102444800):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_reminders({"subscriptions": [{"expiry": bad}]})

    def test_only_unambiguous_seconds_are_accepted(self):
        self.assertEqual(store._subscription_expiry("upload=8; Expire = 1920000000 ; total=9"), 1920000000)
        for bad in (None, "expire=0", "expired=1920000000", "expire=1920000000000", "expire=9999999999",
                    "expire=1920000000, expire=1920000000", "expire=1;expire=1920000000",
                    "expire=1920000000;expire=", "expire=1920000000\r\nextra", "expire=" + "7" * 10000):
            self.assertIsNone(store._subscription_expiry(bad))

    def test_https_metadata_only_comes_from_final_response(self):
        with (patch.object(store.socket, "create_connection"),
              patch.object(store.ssl, "create_default_context"),
              patch.object(store.http.client, "HTTPResponse") as tunnel,
              patch.object(store.http.client, "HTTPConnection") as connection):
            tunnel.return_value.status = 200
            dns, subscription = MagicMock(), MagicMock()
            for response, raw, expiry in ((dns, b'{"Status":0,"Answer":[{"type":1,"data":"8.8.8.8"}]}', 2000000000),
                                          (subscription, b"payload", 1900000000)):
                response.__enter__.return_value = response
                response.status = 200
                response.read.return_value = raw
                response.getheader.side_effect = {"Subscription-Userinfo": f"expire={expiry};other=ignored"}.get
            connection.return_value.getresponse.side_effect = [dns, subscription]
            metadata = {}
            result = store.fetch_subscription("https://provider.example.org/x", "http://127.0.0.1:8787",
                                              metadata=metadata)
            self.assertEqual(result, b"payload")
            self.assertEqual(metadata, {"expiry": 1900000000})
            self.assertNotIn("Subscription-Userinfo", str(dns.getheader.call_args_list))

    def test_manual_override_and_missing_header_survive_refresh(self):
        sub = {"source": "file"}
        apply_subscription_expiry(sub, {"expiry": 1900000000})
        self.assertNotIn("expiry", sub)
        sub["source"] = "url"
        apply_subscription_expiry(sub, {"expiry": 1900000000})
        apply_subscription_expiry(sub, {"expiry": 1900000001})
        apply_subscription_expiry(sub, {})
        self.assertEqual((sub["expiry_source"], sub["expiry"]), ("header", 1900000001))
        sub.update(expiry_source="manual", expiry="2032-02-29")
        apply_subscription_expiry(sub, {"expiry": 1900000002})
        self.assertEqual(sub["expiry"], "2032-02-29")


class ReminderUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.enterContext(patch.object(QSystemTrayIcon, "isSystemTrayAvailable", return_value=False))
        self.enterContext(patch("claude_net.proxy_pages.clash_status", return_value=("测试", "测试", "测试")))
        state = example_state()
        for account in state["accounts"]:
            account.pop("service_times", None)
        state["accounts"][1]["service_times"] = {"claude": {"expiry": "2020-01-01"}}
        state["subscriptions"][0].update(expiry="2021-01-01")
        self.window = open_window(state)
        self.addCleanup(close_window, self.window)

    def test_sub_and_account_edits_are_independent(self):
        win = self.window
        self.assertFalse(win.reminders.notify)
        self.assertIn("2", win.scroll.widget().findChild(ReminderButton).text())
        initial = win.state["selected"]
        center = ReminderCenter(win)
        self.addCleanup(center.close)
        center.show()
        self.app.processEvents()
        rows = center.findChildren(QPushButton, "expiryRow")
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(x.height() >= x.layout().minimumSize().height() for x in rows))
        self.assertLessEqual(center.width(), center.screen().availableGeometry().width())

        def renew():
            dlg = self.app.activeModalWidget()
            dlg.edits["expiry"].setDate(QDate(2090, 2, 1))
            dlg.submit()

        QTimer.singleShot(0, renew)
        QTest.keyClick(rows[0], Qt.Key_Return)
        self.app.processEvents()
        self.assertEqual(win.state["selected"], initial)
        self.assertEqual(win.state["accounts"][1]["service_times"]["claude"]["expiry"], "2090-02-01")
        self.assertEqual(win.reminders.count, 1)
        sub_button = next(w for w in center.findChildren(QPushButton, "expiryRow")
                          if w.isVisible() and not w.item.product)

        def clear():
            dlg = self.app.activeModalWidget()
            dlg.enabled.setChecked(False)
            dlg.submit()

        QTimer.singleShot(0, clear)
        QTest.mouseClick(sub_button, Qt.LeftButton)
        self.app.processEvents()
        self.assertNotIn("expiry", win.store.state["subscriptions"][0])
        self.assertEqual(win.reminders.count, 0)

    def test_settings_and_subscription_row(self):
        win = self.window
        center = ReminderCenter(win)
        center.days.setValue(3)
        center.enabled.click()
        self.assertFalse(center.days.isEnabled())
        center.submit()
        self.assertEqual(win.store.state["reminders"], {"enabled": False, "days": 3})
        self.assertEqual(win.reminders.count, 0)
        self.assertEqual(len(win.reminders.records), 2)
        win.goto(6)
        self.app.processEvents()
        entry = win.scroll.widget().findChild(QPushButton, "subscriptionExpiry")
        self.assertIn("2021-01-01", entry.text())

        def update():
            dlg = self.app.activeModalWidget()
            dlg.edit.setDate(QDate(2032, 2, 29))
            dlg.submit()

        QTimer.singleShot(0, update)
        QTest.mouseClick(entry, Qt.LeftButton)
        self.assertEqual(win.store.state["subscriptions"][0]["expiry"], "2032-02-29")

    def test_unchanged_header_keeps_exact_timestamp(self):
        sub = dict(id="s", name="示例", source="url", expiry=1900000001, expiry_source="header")
        dialog = SubscriptionDateDialog(self.window, sub)
        dialog.submit()
        self.assertEqual(dialog.value, 1900000001)

    def test_stale_edit_cannot_overwrite_refreshed_date(self):
        win = self.window
        win.goto(6)
        entry = win.scroll.widget().findChild(QPushButton, "subscriptionExpiry")

        def change_during_dialog():
            win.save(lambda state: state["subscriptions"][0].update(expiry="2033-01-01"))
            dialog = self.app.activeModalWidget()
            dialog.edit.setDate(QDate(2034, 1, 1))
            dialog.submit()

        with patch.object(win, "warn") as warn:
            QTimer.singleShot(0, change_during_dialog)
            entry.click()
            warn.assert_called_once()
        self.assertEqual(win.store.state["subscriptions"][0]["expiry"], "2033-01-01")

    def test_empty_center_cancel_preserves_settings(self):
        win = self.window
        win.state["accounts"][1].pop("service_times")
        win.state["subscriptions"][0].pop("expiry")
        win.reminders.refresh()
        before = deepcopy(win.state)
        observed = []

        def dismiss():
            dialog = self.app.activeModalWidget()
            observed.append(len(dialog.findChildren(QPushButton, "expiryRow")))
            dialog.days.setValue(90)
            QTest.keyClick(dialog, Qt.Key_Escape)

        QTimer.singleShot(0, dismiss)
        win.reminders.open_center()
        self.assertEqual(observed, [0])
        self.assertEqual(win.state, before)

    def test_private_daily_digest_quiet_hours_and_restart(self):
        win = self.window
        win.tray = MagicMock()
        self.addCleanup(setattr, win, "tray", None)
        self.enterContext(patch.object(QSystemTrayIcon, "supportsMessages", return_value=True))
        manager = win.reminders
        manager.notify = True  # A mock replaces the entire tray.
        win.hide()
        manager.tick(datetime(2030, 1, 1, 7, 59))
        manager.tick(datetime(2030, 1, 1, 22))
        win.tray.showMessage.assert_not_called()
        manager.tick(datetime(2030, 1, 1, 8))
        manager.tick(datetime(2030, 1, 1, 10))
        win.tray.showMessage.assert_called_once()
        title, body, *_ = win.tray.showMessage.call_args.args
        self.assertIn("2 项已到期", body)
        for key in ("工作订阅", "研究与写作", "Claude", "2021-01-01"):
            self.assertNotIn(key, title + body + str(win.store.state["reminders"]))
        win.state = win.store.load()
        restart = ReminderManager(win)
        restart.notify = True
        restart.tick(datetime(2030, 1, 2, 10))
        win.tray.showMessage.assert_called_once()
        win.state["subscriptions"][0]["expiry"] = "2030-01-03"
        restart.tick(datetime(2030, 1, 2, 11))
        self.assertEqual(win.tray.showMessage.call_count, 2)
        win.state["reminders"]["enabled"] = False
        restart.tick(datetime(2030, 1, 3, 8))
        self.assertEqual(win.tray.showMessage.call_count, 2)

    def test_load_nodes_keeps_pair_and_import_metadata(self):
        def download(value, *, metadata=None):
            if metadata is not None:
                metadata["expiry"] = 1900000011
            return b"proxies:\n- {name: test, type: http, server: sample.example.org, port: 443}\n"

        win = self.window
        url = "https://provider.example.org/fake"
        with (patch("claude_net.window.fetch_subscription", side_effect=download),
              patch.object(win, "task", side_effect=lambda work, done: done(work()))):
            nodes, skipped = load_nodes("url", url)
            self.assertEqual((len(nodes), skipped), (1, {}))
            win.import_task("示例", "url", url)
        self.assertEqual(win.store.state["subscriptions"][-1]["expiry"], 1900000011)
        self.assertEqual(win.store.state["subscriptions"][0]["expiry"], "2021-01-01")
