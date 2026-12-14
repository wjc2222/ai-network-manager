"""Exercise the native route editor with synthetic data and no network access."""
import copy
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QDialog, QPushButton, QWidget

from claude_net.dialogs import AccountForm
from claude_net.model import ROUTE_LABELS, fingerprint
from claude_net.theme import CSS, init_fonts


class RouteDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        init_fonts(cls.app)

    def setUp(self):
        self.host = QWidget()
        self.host.setStyleSheet(CSS)
        self.state = {"subscriptions": [
            {"name": "测试线路 " + key, "id": key * 32,
             "nodes": [{"type": "http", "name": "private-" + key, "server": key + ".example.org", "port": 443}]}
            for key in ("a", "b")]}
        self.home = {"name": "Residential", "type": "http", "server": "home.example.org",
                     "port": 8080, "username": "test-user", "password": "test-password"}
        self.fixed = fingerprint(self.state["subscriptions"][0]["nodes"][0])
        self.legacy = dict(id="d" * 32, name="账号甲", sub="a" * 32, front=self.fixed,
                           last=self.fixed, expected="1.1.1.1", residential=self.home, blocked=[],
                           target="gemini_chrome", web_browser="Chrome")

    def tearDown(self):
        self.host.close()
        self.host.deleteLater()
        self.app.processEvents()

    def form(self, existing=None):
        form = AccountForm(self.host, self.state, existing)
        form.show()
        self.app.processEvents()
        return form

    def choose(self, form, mode):
        form.route.setCurrentIndex(form.route.findData(mode))
        self.app.processEvents()
        self.assertEqual(form.route.currentData(), mode)

    def test_chain_default_and_layout_fit_with_error_message(self):
        f = self.form()
        self.assertEqual([f.route.itemData(i) for i in range(f.route.count())], list(ROUTE_LABELS))
        self.assertEqual(f.route.currentData(), "chain")
        self.assertTrue(all(w.isVisible() for w in (f.sub, f.front, f.server, f.kind, f.secret, f.ip)))
        f.submit()
        self.app.processEvents()
        self.assertTrue(f.error.isVisible())
        self.assertLessEqual(f.frameGeometry().height(), 660)
        save = next(b for b in f.findChildren(QPushButton) if b.text() == "保存账号")
        self.assertTrue(f.rect().contains(save.geometry()))
        self.assertGreater(save.geometry().top(), f.error.geometry().bottom())

    def test_without_subscription_can_save_home_and_missing_subscription_is_actionable(self):
        self.state["subscriptions"] = []
        f = self.form()
        self.assertEqual(f.route.currentData(), "residential")
        self.assertFalse(f.sub.isVisible() or f.front.isVisible())
        f.name.setText("家宽账号")
        f.server.setText(self.home["server"])
        f.ip.setText("1.1.1.1")
        for mode in ("subscription", "chain"):
            self.choose(f, mode)
            self.assertIn("导入订阅", f.error.text())
            self.assertTrue(f.error.isVisible())
            f.submit()
            self.assertFalse(hasattr(f, "result_data"))
        self.choose(f, "residential")
        self.assertFalse(f.error.isVisible())
        f.submit()
        self.assertEqual(f.result(), QDialog.Accepted)
        self.assertEqual(f.result_data["route"], "residential")
        self.assertEqual(f.result_data["expected"], "1.1.1.1")
        self.assertEqual([f.result_data[k] for k in ("sub", "front", "last")], ["", "", ""])

    def test_chain_edit_preserves_legacy_pin_and_defaults(self):
        f = self.form(self.legacy)
        self.assertEqual(f.front.currentData(), self.fixed)
        self.assertEqual(f.route.currentData(), "chain")
        self.assertNotIn("private-", f.front.currentText())
        f.submit()
        for key in ("id", "sub", "front", "residential", "expected", "target", "web_browser"):
            self.assertEqual(f.result_data[key], self.legacy[key])

    def test_subscription_cannot_reuse_residential_credentials_ip_or_pin(self):
        before = copy.deepcopy(self.legacy)
        f = self.form(self.legacy)
        chain_height = f.height()
        self.choose(f, "subscription")
        self.assertLess(f.height(), chain_height)
        self.assertTrue(f.sub.isVisible() and f.front.isVisible())
        self.assertTrue(all(not w.isVisible() for w in (f.kind, f.server, f.port, f.user, f.secret)))
        self.assertNotIn("前置", f.form.labelForField(f.front).text())
        self.assertEqual(f.ip.text(), "")
        self.assertIn("自动锁定", f.ip.placeholderText())
        self.assertEqual(f.front.currentData(), "")
        f.submit()
        self.assertEqual(f.result(), QDialog.Accepted)
        self.assertEqual(f.result_data["route"], "subscription")
        self.assertEqual(f.result_data["sub"], self.legacy["sub"])
        self.assertIsNone(f.result_data["residential"])
        self.assertNotIn("test-password", str(f.result_data))
        self.assertEqual([f.result_data[k] for k in ("front", "last", "expected")], ["", "", ""])
        self.assertEqual(self.legacy, before)

    def test_house_ip_shared_between_house_modes_only_and_paste_stays_available(self):
        f = self.form(self.legacy)
        self.choose(f, "residential")
        self.assertEqual(f.ip.text(), "1.1.1.1")
        f.ip.setText("8.8.8.8")
        self.choose(f, "subscription")
        f.ip.setText("9.9.9.9")
        self.choose(f, "chain")
        self.assertEqual(f.ip.text(), "8.8.8.8")
        self.choose(f, "residential")
        with patch("claude_net.dialogs.QInputDialog.getText",
                   return_value=("socks5://sample:pass@other.example.org:1081", True)):
            f.paste_record()
        f.submit()
        self.assertEqual(f.result_data["residential"]["type"], "socks5")
        self.assertEqual(f.result_data["residential"]["port"], 1081)
        self.assertEqual(f.result_data["expected"], "8.8.8.8")
        self.assertEqual([f.result_data[k] for k in ("sub", "front", "last")], ["", "", ""])

    def test_existing_subscription_opens_without_home_and_clears_stale_binding(self):
        existing = dict(self.legacy, route="subscription", residential=None, expected="9.9.9.9")
        f = self.form(existing)
        self.assertEqual(f.front.currentData(), self.fixed)
        self.assertEqual(f.ip.text(), "9.9.9.9")
        self.assertFalse(f.server.isVisible())
        f.sub.setCurrentIndex(1)
        self.assertEqual(f.front.currentData(), "")
        self.assertEqual(f.ip.text(), "")
        f.front.setCurrentIndex(1)
        f.submit()
        self.assertEqual(f.result_data["sub"], "b" * 32)
        self.assertEqual(f.result_data["front"], fingerprint(self.state["subscriptions"][1]["nodes"][0]))
        self.assertEqual(f.result_data["last"], "")
        self.assertIsNone(f.result_data["residential"])

    def test_missing_bound_node_does_not_silently_become_automatic(self):
        f = self.form(dict(self.legacy, front="gone"))
        f.submit()
        self.assertFalse(hasattr(f, "result_data"))
        self.assertIn("节点", f.error.text())
        f.front.setCurrentIndex(0)
        f.submit()
        self.assertEqual(f.result_data["front"], "")
