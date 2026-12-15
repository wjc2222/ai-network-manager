"""Integration coverage for the six destinations, with isolated account storage."""
from copy import deepcopy
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QPushButton, QWidget, QLineEdit
from claude_net.account_extras import AccountExtras
from claude_net.dialogs import AccountForm, SubForm, RefreshForm
from claude_net.model import read_state
from claude_net.onboarding import SetupWizard
from claude_net.reminders import ReminderCenter
from claude_net.store import Store
from claude_net.window import MainWindow
from test_account_cards import close_window, example_state, SampleStore


class WorkspaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"LOCALAPPDATA": str(self.tmp)}))
        self.data = example_state()
        self.data["privacy"] = False
        self.data["subscriptions"][0]["expiry"] = "2032-09-12"
        self.store = SampleStore(self.data)

    def window(self):
        w = MainWindow(self.store)
        self.addCleanup(close_window, w)
        w.resize(890, 650)
        w.show()
        self.app.processEvents()
        return w

    def test_masking_is_temporary_across_pages_and_reminders(self):
        w = self.window()
        w.toggle_discreet()
        def check(view):
            self.app.processEvents()
            full = []
            for control in view.findChildren(QWidget):
                if control.isVisible():
                    full.extend([control.toolTip(), control.accessibleName()])
                    if isinstance(control, (QLabel, QPushButton)):
                        full.append(control.text())
            for leak in ("设计工作室", "工作订阅", "示例 A", "1.1.1.1"):
                self.assertNotIn(leak, "\n".join(full), w.navindex)
        for index in (0, 1, 7, 5, 6, 11):
            w.goto(index)
            if index == 1:
                w.update_overview()
            check(w.scroll.widget())
        d = ReminderCenter(w)
        d.show()
        check(d)
        d.reject()
        form = AccountForm(w, w.state, w.selected())
        self.assertTrue(form.private)
        self.assertFalse(form.front_eye.isEnabled())
        self.assertEqual(form.name.echoMode(), QLineEdit.Password)
        self.assertNotIn("工作订阅", form.sub.currentText())
        form.reject()
        w.toggle_discreet()
        w.goto(1)
        self.app.processEvents()
        self.assertIn("设计工作室", w.route_trend.name.toolTip())
        self.assertEqual(self.store.load(), self.data)

    def test_ip_details_are_manual_and_bound_to_the_current_verified_session(self):
        w = self.window()
        w.route_token = object()
        w.port, w.exit_generation, w.mode = 51234, 9, "up"
        w.account_id = w.state["selected"]
        w.front, w.last_check, w.actual = "长节点"*24, "10:00:00", "198.51.100.101"
        try:
            with patch.object(w, "session") as session, patch.object(w, "site") as visit:
                session.active = True
                session.is_verified.return_value = True
                w.goto(0)
                self.app.processEvents()
                self.assertEqual(w.scroll.horizontalScrollBar().maximum(), 0)
                visit.assert_not_called()
                lookup = w.scroll.widget().findChild(QPushButton, "lookupIP")
                w.exit_generation += 1
                lookup.click()
                visit.assert_not_called()
                w.draw()
                w.scroll.widget().findChild(QPushButton, "lookupIP").click()
                visit.assert_called_once_with(0)
                self.assertEqual(w.navindex, 2)
                self.assertEqual(w.environment_tab, "sites")
        finally:
            w.mode, w.route_token = "idle", None

    def test_changed_default_keeps_running_windows_visible(self):
        w = self.window()
        w.app_open = {"chrome", "gpt_web", "antigravity"}
        with patch.object(w, "start") as start:
            self.assertTrue(w.change_target("browser"))
            running = w.scroll.widget().findChild(QLabel, "runningWindows")
            for title in ("Claude · Chrome", "ChatGPT · Edge", "Antigravity"):
                self.assertIn(title, running.text())
            start.assert_not_called()
        w.app_open.clear()

    def test_dialog_cancel_enter_never_commits_or_downloads(self):
        w = self.window()
        a = w.selected()
        for key in (Qt.Key_Return, Qt.Key_Enter):
            modifier = Qt.KeypadModifier if key == Qt.Key_Enter else Qt.NoModifier
            for d in (RefreshForm(w, "订阅"), AccountForm(w, w.state, a), AccountExtras(w, a, a["name"])):
                d.show()
                self.app.processEvents()
                action = next(b for b in d.findChildren(QPushButton) if b.text() == "取消")
                action.setFocus()
                QTest.keyClick(action, key, modifier)
                self.assertFalse(d.isVisible())
                self.assertEqual(d.result(), QDialog.Rejected)
                d.deleteLater()
            self.assertEqual(self.store.load(), self.data)
            wizard = SetupWizard(w, w.state)
            wizard.show()
            wizard.name.setText("离线新建")
            wizard.next_step()
            wizard.route_cards["subscription"].click()
            wizard.next_step()
            states = []
            def cancel():
                d = self.app.activeModalWidget()
                if not isinstance(d, SubForm):
                    if d:
                        d.reject()
                    return
                d.source.setCurrentIndex(1)
                d.name.setText("临时资料")
                d.url.setText("https://example.invalid/test")
                d.direct.setChecked(True)
                d.direct.setFocus()
                QTest.keyClick(d.direct, key, modifier)
                states.append(d.isVisible())
                action = next(b for b in d.findChildren(QPushButton) if b.text() == "取消")
                action.setFocus()
                QTest.keyClick(action, key, modifier)
                states.append(d.result())
                if d.isVisible():
                    d.reject()
            with patch("claude_net.dialogs.verge_profiles", return_value=[]), patch("claude_net.window.load_nodes") as load:
                QTimer.singleShot(10, cancel)
                wizard.import_subscription()
                self.assertEqual(states, [True, QDialog.Rejected])
                self.assertIsNone(wizard._job)
                load.assert_not_called()
            wizard.reject()

    def test_draft_and_profile_commit_together_before_launch(self):
        w = self.window()
        original = deepcopy(w.state)
        sub = dict(self.data["subscriptions"][0], id="d"*32, name="新订阅")
        def fill(form):
            form.name.setText("新档案")
            form.target.setCurrentIndex(form.target.findData("gpt_web"))
            form.next_step()
            form.route_cards["subscription"].click()
            form.next_step()
            form._source_form = QDialog(form)
            form._loaded(deepcopy(sub), "")
            form.next_step()
            self.assertEqual(form.step, 3)
            self.assertEqual(w.state, original)
            form.advance.click()
            return form.result()
        with patch.object(SetupWizard, "exec", fill), patch.object(w, "start") as start:
            with patch.object(self.store, "save", side_effect=OSError), patch.object(w, "warn") as warn:
                w.account_form()
                warn.assert_called_once()
                self.assertEqual(w.state, original)
                self.assertEqual(self.store.load(), self.data)
                start.assert_not_called()
            w.account_form()
            start.assert_called_once_with("gpt_web")
            saved = self.store.load()
            self.assertEqual(saved["accounts"][:-1], original["accounts"])
            self.assertEqual(saved["accounts"][-1]["id"], saved["selected"])
            self.assertEqual(saved["accounts"][-1]["sub"], sub["id"])
            self.assertEqual(saved["subscriptions"][-1], sub)
            self.assertEqual(w.navindex, 0)

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI")
    def test_existing_encrypted_file_and_profile_survive_navigation_and_edit(self):
        self.store = Store(self.tmp / "state.dpapi")
        self.store.save(self.data)
        before = self.store.path.read_bytes()
        marker = self.tmp / "ClaudeNetworkManager" / "profiles" / self.data["selected"] / "sentinel"
        marker.parent.mkdir(parents=True)
        marker.write_bytes(b"offline example")
        w = self.window()
        for page in (0, 7, 5, 2, 10, 1, 3, 4, 6, 9, 11):
            w.goto(page)
            self.app.processEvents()
            self.assertEqual(w.scroll.horizontalScrollBar().maximum(), 0, page)
        self.assertEqual(before, self.store.path.read_bytes())
        self.assertTrue(w.save(lambda s: s["accounts"][0].update(note="新备注")))
        saved = read_state(self.store)
        self.assertEqual(saved["accounts"][0].pop("note"), "新备注")
        self.assertEqual(saved["accounts"], self.data["accounts"])
        self.assertEqual(saved["subscriptions"], self.data["subscriptions"])
        self.assertEqual(marker.read_bytes(), b"offline example")
