"""End-to-end UI and worker checks with a controlled core, no real accounts."""
import os
import threading
import time
import unittest
from copy import deepcopy
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from claude_net.exit_details import ExitDetails
from claude_net.model import fingerprint, make_account, read_state, replace_subscription
from claude_net.proxy_pages import bind_front
from claude_net.session import Session
from test_account_cards import SampleStore, close_window, example_state, open_window, visible_cards


class CheckModel(unittest.TestCase):
    def setUp(self):
        self.state = example_state()
        self.record = {"result": "passed", "at": 1797000000}
        for account in self.state["accounts"]:
            account["exit_check"] = self.record.copy()

    def test_invalid_optional_record_is_ignored_without_losing_an_account(self):
        for value in (None, {"result": []}, dict(self.record, at=True),
                      dict(self.record, at=2**80), dict(self.record, ip="sample"),
                      dict(self.record, result="live")):
            self.state["accounts"][0]["exit_check"] = value
            accounts = read_state(SampleStore(self.state))["accounts"]
            self.assertNotIn("exit_check", accounts[0])
            self.assertEqual(accounts[1]["exit_check"], self.record)

    def test_residential_legacy_state_without_subscription_key(self):
        del self.state["accounts"][2]["sub"]
        old = read_state(SampleStore(self.state))
        self.assertEqual(old["accounts"][2]["sub"], "")

    def test_rename_keeps_record_and_changed_landing_or_pin_invalidates(self):
        account = self.state["accounts"][0]
        node = account["residential"]
        data = dict(name="renamed", sub=account["sub"], kind="HTTPS", server=node["server"],
                    port=node["port"], user=node["username"], pwd=node["password"],
                    expected=account["expected"], existing=account)
        self.assertEqual(make_account(**data)["exit_check"], self.record)
        for key, value in (("expected", "8.8.8.8"), ("pwd", "different"), ("port", 1234),
                           ("route", "subscription"), ("fixed", "another")):
            self.assertNotIn("exit_check", make_account(**dict(data, **{key: value})))

    def test_rebinding_or_refresh_invalidates_only_affected_accounts(self):
        accounts = self.state["accounts"]
        sub = self.state["subscriptions"][0]
        node = sub["nodes"][0]
        replace_subscription(self.state, sub["id"], [dict(node, name="new alias")])
        self.assertTrue(all(a.get("exit_check") for a in accounts))
        bind_front(self.state, accounts[0]["id"], sub["id"], fingerprint(node))
        self.assertNotIn("exit_check", accounts[0])
        with self.assertRaises(ValueError):
            replace_subscription(self.state, sub["id"], [dict(node, port=99)])
        self.assertEqual(accounts[1]["exit_check"], self.record)
        replace_subscription(self.state, sub["id"], [node, dict(node, port=99)])
        self.assertNotIn("exit_check", accounts[1])
        self.assertEqual(accounts[2]["exit_check"], self.record)


class CardChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.w = open_window(example_state())
        self.addCleanup(close_window, self.w)
        self.enterContext(patch.object(self.w, "usable_profile", return_value=True))
        self.core = Mock(port=15027)
        self.proof = {"ip": "1.1.1.1", "probes": ["first.invalid", "second.invalid"]}
        self.core.verify.return_value = self.proof
        self.factory = Mock(return_value=self.core)
        self.enterContext(patch("claude_net.window.Session",
                                lambda emit: Session(emit, core=self.factory, locate=lambda: "isolated")))
        self.addCleanup(self.shutdown)
        self.tile = visible_cards(self.w)[0]
        self.action = self.tile.findChild(QPushButton, "cardCheckExit")
        self.owner = self.w.state["selected"]

    def shutdown(self):
        if self.w.session.active:
            self.w.session.stop()
            self.w.session.thread.join(3)
        self.app.processEvents()

    def wait(self, predicate):
        deadline = time.monotonic() + 4
        while not predicate() and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertTrue(predicate())

    def test_one_click_probe_releases_core_and_persists_only_summary(self):
        self.assertIsNone(visible_cards(self.w)[1].findChild(QPushButton, "cardCheckExit"))
        self.w.probe_account_exit(self.w.state["accounts"][1]["id"])
        self.factory.assert_not_called()
        self.action.click()
        self.assertFalse(self.action.isEnabled())
        self.w.probe_account_exit(self.owner)
        self.wait(lambda: self.w.route_token is None)
        self.factory.assert_called_once()
        self.core.stop.assert_called_once()
        self.assertFalse(self.w.session.active)
        self.assertEqual(self.w.mode, "idle")
        self.assertEqual(self.w.actual, "")
        self.assertTrue(self.action.isEnabled())
        self.assertIn("上次通过", self.tile.exit_status.text())
        self.assertNotIn("实测", self.tile.exit_pin.text())
        accounts = read_state(self.w.store)["accounts"]
        self.assertEqual(set(accounts[0]["exit_check"]), {"at", "result"})
        self.assertEqual(accounts[0]["exit_check"]["result"], "passed")
        self.assertNotIn("exit_check", accounts[1])
        self.assertNotIn("first.invalid", str(accounts))

    def test_recheck_coalesces_clicks_and_rejects_old_session(self):
        self.w.start("verify")
        self.wait(lambda: self.w.mode == "up")
        self.assertEqual(self.action.text(), "复测出口")
        token = self.w.route_token
        self.action.click()
        self.w.check_exit()
        self.assertTrue(self.w.rechecking)
        self.wait(lambda: not self.w.rechecking)
        self.assertEqual(self.core.verify.call_count, 2)
        self.assertEqual(self.tile.exit_status.text(), "出口已验证")
        self.assertTrue(self.w.session.active)
        self.w.stop_line()
        self.wait(lambda: self.w.route_token is None)
        self.assertTrue(all(t.primary.isEnabled() for t in visible_cards(self.w)))
        self.w.receive_route("failed", (token, self.owner, {"check_result":"mismatch"}))
        self.assertEqual(self.w.selected()["exit_check"]["result"], "passed")

    def test_cancelled_one_shot_does_not_replace_history(self):
        original = {"result": "failed", "at": 1797000000}
        self.w.selected()["exit_check"] = original
        entered, release = threading.Event(), threading.Event()
        def slow():
            entered.set()
            release.wait(3)
            return self.proof
        self.core.verify.side_effect = slow
        self.action.click()
        self.wait(entered.is_set)
        self.w.stop_line()
        release.set()
        self.wait(lambda: self.w.route_token is None)
        self.core.stop.assert_called_once()
        self.assertEqual(self.w.selected()["exit_check"], original)

    def test_unverified_exit_and_mismatch_never_store_observed_ip(self):
        self.core.verify.return_value = dict(self.proof, probes=["one.invalid"] * 2)
        self.action.click()
        self.wait(lambda: self.w.route_token is None)
        self.assertEqual(self.w.selected()["exit_check"]["result"], "failed")
        self.core.verify.return_value = dict(self.proof, ip="9.9.9.9")
        self.action.click()
        self.wait(lambda: self.w.route_token is None)
        self.assertEqual(self.w.selected()["exit_check"]["result"], "mismatch")
        self.assertNotIn("9.9.9.9", str(self.w.store.load()))
        self.assertNotIn("9.9.9.9", self.tile.exit_status.text())

    def test_check_while_details_open_updates_only_current_card(self):
        other = self.w.state["accounts"][1]
        before = deepcopy(other)
        dialog = ExitDetails(self.w, self.w.selected())
        self.addCleanup(dialog.close)
        dialog.show()
        self.assertEqual(dialog.result.text(), "暂无记录")
        dialog.verify.click()
        self.wait(lambda: self.w.route_token is None)
        self.assertEqual(dialog.result.text(), "核验通过")
        self.assertTrue(dialog.time.text())
        QTest.keyClick(dialog, Qt.Key_Escape)
        self.assertFalse(dialog.isVisible())
        self.assertEqual(self.w.state["accounts"][1], before)
        self.assertIsNone(ExitDetails(self.w, other).verify)

    def test_automatic_check_coalesced_until_end_and_unrelated_failure_ignored(self):
        self.w.account_id = self.owner
        self.w.mode = "up"
        self.w.on_event("recheck", self.proof)
        self.assertNotIn("exit_check", self.w.store.load()["accounts"][0])
        self.w.on_event("failed", {"message": "app failure"})
        self.w.on_event("ended", {})
        self.assertEqual(self.w.store.load()["accounts"][0]["exit_check"]["result"], "passed")

    def test_write_failure_flag_clears_on_retry(self):
        self.w.account_id = self.owner
        with patch.object(self.w.store, "save", side_effect=OSError("private example")):
            self.w.record_exit("passed")
            self.assertIn(self.owner, self.w.unsaved_exit_records)
            self.assertNotIn("private example", str(self.w.logs))
        self.w.flush_exit_records()
        self.assertFalse(self.w.unsaved_exit_records)
        self.assertEqual(self.w.store.load()["accounts"][0]["exit_check"]["result"], "passed")

    def test_rule_change_invalidates_current_account_record(self):
        self.w.account_id = self.owner
        self.w.on_event("failed", {"message":"mismatch", "check_result":"mismatch", "observed":"9.9.9.9"})
        self.w.on_event("ended", {})
        self.assertTrue(self.w.measured_home_exit())
        self.w.change_block("example.invalid", True)
        self.assertNotIn("exit_check", self.w.selected())
        self.assertFalse(self.w.measured_home_exit())
        self.assertEqual(self.w.mode, "idle")
