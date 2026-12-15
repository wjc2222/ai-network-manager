"""Offline Qt checks of account setup and the draft import transaction."""
from copy import deepcopy
import os
import threading
import unittest
from unittest.mock import Mock, mock_open, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QPushButton, QWidget

from claude_net.dialogs import AccountForm, SubForm
from claude_net.model import fingerprint
from claude_net.onboarding import SetupWizard
from claude_net.theme import CSS, init_fonts


NODE = dict(name="节点原名", server="node.example.org", port=443, type="http")
SUB = dict(name="测试订阅", id="b"*32, nodes=[NODE, dict(NODE, name="别名")])
URL = "https://provider.example.org/sub?token=synthetic"
YAML = b"proxies:\n- {type: http, name: sample, server: node.example.org, port: 443}\n"


class SetupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        init_fonts(cls.app)

    def setUp(self):
        self.host = QWidget()
        self.host.setStyleSheet(CSS)
        self.host.open_guide = Mock()
        self.state = dict(accounts=[dict(name="已有账号")], subscriptions=[deepcopy(SUB)])

    def tearDown(self):
        self.host.close()
        self.host.deleteLater()
        self.app.processEvents()

    def wizard(self):
        self.before = deepcopy(self.state)
        d = SetupWizard(self.host, self.state)
        d.show()
        self.app.processEvents()
        return d

    def details(self, mode):
        d = self.wizard()
        d.name.setText("工作")
        d.next_step()
        QTest.mouseClick(d.route_cards[mode], Qt.LeftButton)
        d.next_step()
        self.app.processEvents()
        self.assertEqual(d.step, 2)
        self.assertEqual(d.route.currentData(), mode)
        return d

    def test_step_validation_help_keyboard_and_launch(self):
        d = self.wizard()
        d.next_step()
        self.assertEqual(d.step, 0)
        d.name.setText(" 已有账号 ")
        d.next_step()
        self.assertIn("已使用", d.error.text())
        d.name.setText("新账号")
        d.target.setCurrentIndex(d.target.findData("gemini_chrome"))
        d.help_button.click()
        self.host.open_guide.assert_called_once_with("account", parent=d)
        QTest.keyClick(d.name, Qt.Key_Return)
        self.assertEqual(d.step, 1)
        QTest.keyClick(d.route_cards["subscription"], Qt.Key_Space)
        QTest.keyClick(d.advance, Qt.Key_Return)
        self.assertFalse(d.server.isVisible())
        self.assertTrue(d.sub.isVisible())
        self.assertNotIn("节点原名", d.front.itemText(1))
        d.front_eye.click()
        d.front.setCurrentIndex(2)
        self.assertEqual(d.front.currentText(), "别名")
        d.next_step()
        self.assertEqual(d.step, 3)
        self.assertFalse(hasattr(d, "result_data"))
        d.advance.click()
        self.assertEqual(d.result(), QDialog.Accepted)
        self.assertTrue(d.launch_after)
        self.assertEqual(d.value["web_browser"], "Chrome")
        self.assertEqual(d.result_data["front"], fingerprint(NODE))
        self.assertEqual(d.value["front_alias"], "别名")
        self.assertEqual(d.value["expected"], "")
        self.assertIsNone(d.value["residential"])
        self.assertEqual(self.state, self.before)

    def test_chain_paste_help_back_and_save_without_launch(self):
        d = self.details("chain")
        d.front.setCurrentIndex(1)
        with patch("claude_net.dialogs.QInputDialog.getText",
                   return_value=("socks5://person:private@home.example.org:1081", True)):
            d.paste_record()
        d.home_help.click()
        self.host.open_guide.assert_called_with("residential", parent=d)
        d.next_step()
        self.assertIn("IPv4", d.error.text())
        d.ip.setText("1.1.1.1")
        d.next_step()
        self.assertEqual(d.step, 3)
        texts = " ".join(item.text() for item in d.review.findChildren(QLabel))
        for sensitive in ("person", "private", "home.example.org", "1.1.1.1"):
            self.assertNotIn(sensitive, texts)
        d.back.click()
        d.back.click()
        d.route_cards["subscription"].click()
        d.next_step()
        self.assertEqual(d.ip.text(), "")
        self.assertEqual(d.front.currentIndex(), 0)
        d.back.click()
        d.route_cards["chain"].click()
        d.next_step()
        self.assertEqual(d.ip.text(), "1.1.1.1")
        self.assertEqual(d.front.currentIndex(), 1)
        d.next_step()
        d.save_only.click()
        self.assertEqual(d.result(), QDialog.Accepted)
        self.assertFalse(d.launch_after)
        self.assertEqual(d.value["residential"]["port"], 1081)
        self.assertEqual(d.value["residential"]["type"], "socks5")
        self.assertEqual(self.state, self.before)

    def test_review_enter_activates_only_focused_action(self):
        for key in (Qt.Key_Return, Qt.Key_Enter):
            for text in ("仅保存", "上一步", "取消", "图文帮助", "保存并验证后打开"):
                with self.subTest(key=key, button=text):
                    d = self.details("subscription")
                    d.next_step()
                    action = next(b for b in d.findChildren(QPushButton) if b.text() == text)
                    action.setFocus()
                    self.assertIs(d.focusWidget(), action)
                    QTest.keyClick(action, key, Qt.KeypadModifier if key == Qt.Key_Enter else Qt.NoModifier)
                    self.assertEqual(d.launch_after, text == "保存并验证后打开")
                    self.assertEqual(d.result() == QDialog.Accepted, text in ("仅保存", "保存并验证后打开"))
                    self.assertEqual(d.isVisible(), text in ("上一步", "图文帮助"))
                    self.assertEqual(d.step, 2 if text == "上一步" else 3)
                    if text == "图文帮助":
                        self.host.open_guide.assert_called_with("start", parent=d)
                    if d.isVisible():
                        d.reject()

    def test_held_enter_cannot_skip_review_or_activate_another_button(self):
        for key in (Qt.Key_Return, Qt.Key_Enter):
            with self.subTest(key=key):
                d = self.details("subscription")
                d.advance.setFocus()
                QTest.keyPress(d.advance, key)
                self.assertEqual(d.step, 3)
                for target in (d.advance, d.save_only, d.back, d):
                    target.setFocus()
                    self.app.sendEvent(target, QKeyEvent(QEvent.KeyPress, key, Qt.NoModifier, "", True))
                    self.assertEqual(d.step, 3)
                    self.assertTrue(d.isVisible())
                    self.assertFalse(d.launch_after)
                    self.assertFalse(hasattr(d, "result_data"))
                QTest.keyRelease(d.advance, key)
                d.advance.setFocus()
                QTest.keyClick(d.advance, key, Qt.ControlModifier)
                self.assertTrue(d.isVisible())
                d.save_only.setFocus()
                QTest.keyClick(d, key)
                self.assertEqual(d.result(), QDialog.Accepted)
                self.assertFalse(d.launch_after)

    def test_residential_does_not_bind_subscription_and_copy_title(self):
        d = self.details("residential")
        self.assertFalse(d.sub.isVisible() or d.import_button.isVisible())
        d.server.setText("home.example.org")
        d.ip.setText("1.1.1.1")
        d.next_step()
        d.save_only.click()
        self.assertEqual(d.value["sub"], "")
        copy = AccountForm(self.host, self.state, d.value, title="复制账号线路")
        self.assertEqual(copy.windowTitle(), "复制账号线路")
        self.assertEqual(copy.server.text(), d.server.text())

    @staticmethod
    def enter_source(form):
        form.name.setText("导入的订阅")
        form.url.setText(URL)
        form.direct.setChecked(True)
        form.submit()
        return form.result()

    def wait_import(self, d):
        for _ in range(200):
            if not d._job:
                return
            QTest.qWait(10)
        self.fail("Import result did not reach the UI thread")

    @patch("claude_net.dialogs.verge_profiles", return_value=[])
    def test_import_failure_retry_metadata_and_consent(self, profiles):
        self.state["subscriptions"] = []
        d = self.details("subscription")
        d.next_step()
        self.assertEqual(d.step, 2)
        self.assertIn("导入订阅", d.error.text())

        def downloaded(value, metadata):
            self.assertEqual(value, URL)
            metadata.update(total_bytes=2000, used_bytes=50)
            return YAML

        with (patch.object(SubForm, "exec", self.enter_source),
              patch("claude_net.window.fetch_subscription", side_effect=ValueError(URL)) as fetch):
            d.import_button.click()
            self.wait_import(d)
            fetch.assert_called_once_with(URL, metadata={}, direct=True)
        self.assertNotIn(URL, d.error.text())
        self.assertTrue(d.error.isVisible())

        def retry(form):
            self.assertEqual(form.url.text(), URL)
            self.assertFalse(form.direct.isChecked())
            form.submit()
            return form.result()

        with (patch.object(SubForm, "exec", retry),
              patch("claude_net.window.fetch_subscription", side_effect=downloaded)):
            d.import_button.click()
            self.wait_import(d)
        self.assertEqual(d.name.text(), "工作")
        self.assertEqual(d.front.count(), 2)
        self.assertEqual(d.imported_subscriptions, [])
        d.front.setCurrentIndex(1)
        d.next_step()
        d.save_only.click()
        sub, = d.imported_subscriptions
        self.assertEqual(d.value["sub"], sub["id"])
        self.assertEqual(sub["used_bytes"], 50)
        self.assertNotIn("direct", sub)
        self.assertEqual(self.state, self.before)

    @patch("claude_net.dialogs.verge_profiles", return_value=[])
    def test_local_yaml_is_only_staged_and_cancel_keeps_pending_front(self, profiles):
        self.state.update(accounts=[], pending_front=dict(sub=SUB["id"], front=fingerprint(NODE)))
        d = self.details("chain")
        self.assertEqual(d.front.currentData(), fingerprint(NODE))

        def local(form):
            form.source.setCurrentIndex(2)
            form.name.setText("本地资料")
            form.file.setText("sample.yaml")
            form.open_guide("subscription")
            self.host.open_guide.assert_called_with("subscription", parent=form)
            form.submit()
            return form.result()

        with (patch.object(SubForm, "exec", local),
              patch("claude_net.window.open", mock_open(read_data=YAML), create=True) as opened,
              patch("claude_net.window.fetch_subscription") as download):
            d.import_button.click()
            self.wait_import(d)
            opened.assert_called_once_with("sample.yaml", "rb")
            download.assert_not_called()
        self.assertEqual(d.sub.currentText(), "本地资料")
        self.assertEqual(d.front.currentIndex(), 0)
        d.server.setText("home.example.org")
        d.ip.setText("1.1.1.1")
        d.next_step()
        self.assertEqual(d.step, 3)
        QTest.keyClick(d, Qt.Key_Escape)
        self.assertEqual(d.result(), QDialog.Rejected)
        self.assertFalse(hasattr(d, "value"))
        self.assertEqual(d.imported_subscriptions, [])
        self.assertEqual(self.state, self.before)

    @patch("claude_net.dialogs.verge_profiles", return_value=[])
    def test_cancel_during_background_import_drops_result(self, profiles):
        d = self.details("subscription")
        release = threading.Event()
        started = threading.Event()
        workers = []

        def delayed(*args, **kwargs):
            workers.append(threading.get_ident())
            started.set()
            release.wait(2)
            return [NODE], {}

        with patch.object(SubForm, "exec", self.enter_source), patch("claude_net.window.load_nodes", delayed):
            d.import_subscription()
            self.assertTrue(started.wait(1))
            self.assertNotEqual(workers, [threading.get_ident()])
            self.assertFalse(d.advance.isEnabled())
            self.assertFalse(d.import_button.isEnabled())
            d.reject()
            release.set()
            self.wait_import(d)
        self.assertEqual(d.result(), QDialog.Rejected)
        self.assertFalse(hasattr(d, "value"))
        self.assertEqual(d.imported_subscriptions, [])
        self.assertEqual(d.subs, self.before["subscriptions"])
        self.assertEqual(self.state, self.before)
