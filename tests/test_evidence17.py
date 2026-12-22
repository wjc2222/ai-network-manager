"""Offline window evidence and generation-bound connection controls."""
import os
import sys
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QLabel, QPushButton

from test_account_cards import SampleStore, close_window, example_state
from claude_net.assessment import Review, SAMPLE_NAMES, evaluate, sample_fields
from claude_net.targets import BROWSER_HOSTS, TARGETS
from claude_net.window import MainWindow


MAC = sys.platform == "darwin"
REFERENCE = "gpt_chrome" if MAC else "inline"


class ScopedEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.w = w = MainWindow(SampleStore(example_state()))
        w.resize(890, 650)
        w.show()
        w.account_id = w.state["selected"]
        w.session = Mock(active=True)
        w.session.is_verified.return_value = True
        w.mode, w.port, w.exit_generation, w.route_token = "up", 51821, 2, object()
        w.actual = "1.1.1.1"
        w.last_env = [dict(name=name, status="ok", detail="样本") for name in ("专用端口", "DoH 解析")]

    def tearDown(self):
        self.w.session.active = False
        self.w.route_token = None
        close_window(self.w)

    def choose(self, key):
        picker = self.w.scroll.widget().findChild(QComboBox, "sampleTarget")
        self.assertGreaterEqual(picker.findData(key), 0)
        picker.setCurrentIndex(picker.findData(key))
        self.assertEqual(self.w.sample_target, key)

    def record(self, ip):
        def submit(dialog):
            dialog.inputs[0].setText(ip)
            dialog.inputs[1].setText(ip)
            for choice in dialog.inputs[2:]:
                choice.setCurrentIndex(1)
            dialog.submit()
            self.assertEqual([edit.text() for edit in dialog.inputs[:2]], ["", ""])
            return dialog.result()
        with patch.object(Review, "exec", submit):
            self.w.review()

    def test_distinct_targets_no_address_retention_or_persistence(self):
        w = self.w
        for key in BROWSER_HOSTS if MAC else TARGETS:
            w.on_event("app", dict(which=key, generation=2))
        w.goto(2)
        self.assertIsNotNone(w.scroll.widget().findChild(QLabel, "socketHealth"))
        self.assertEqual(len(SAMPLE_NAMES), len(TARGETS)+1)
        available = set(BROWSER_HOSTS) if MAC else set(SAMPLE_NAMES)
        picker = w.scroll.widget().findChild(QComboBox, "sampleTarget")
        self.assertEqual({picker.itemData(i) for i in range(picker.count())}, available)
        with patch.object(w.store, "save") as save:
            for key, title in SAMPLE_NAMES.items():
                if key not in available:
                    continue
                with self.subTest(key=key):
                    self.choose(key)
                    self.app.processEvents()
                    self.assertEqual(w.scroll.horizontalScrollBar().maximum(), 0)
                    self.assertIn("仍有未验证项", [v.text() for v in w.scroll.widget().findChildren(QLabel)])
                    dialog = Review(w)
                    self.assertIn(title, dialog.findChild(QLabel, "reviewTitle").text())
                    self.assertEqual(dialog.inputs[0].accessibleName(),
                                     "应用出口" if key in ("desktop", "antigravity") else "网站出口")
                    dialog.reject()
                    self.record("8.8.8.8" if key == REFERENCE else w.actual)
                    expected = "发现出口异常" if key == REFERENCE else "已核对本次样本"
                    self.assertIn(expected, [v.text() for v in w.scroll.widget().findChildren(QLabel)])
            save.assert_not_called()
        self.assertEqual(set(w.manual), available)
        for ip in ("8.8.8.8", w.actual):
            self.assertNotIn(ip, repr((w.manual, w.logs)))
        if MAC:
            self.choose(REFERENCE)
        else:
            with patch.object(w, "show_inline") as show:
                w.site(0)
                show.assert_called_once_with(0)
                self.assertEqual(w.sample_target, "inline")
        w.goto(2)
        self.assertIn("发现出口异常", [v.text() for v in w.scroll.widget().findChildren(QLabel)])
        w.reset_account_scope()
        self.assertFalse(w.manual)

    def test_changed_window_set_retires_sample_even_while_another_page_is_open(self):
        w=self.w
        w.session.window_snapshot.return_value=frozenset({(10,101)})
        if MAC:
            w.on_event("app",dict(which=REFERENCE,generation=2))
            w.session.window_snapshot.side_effect = lambda gen, port, key, instance: (
                frozenset({(11, 110)}) if key == REFERENCE else w.session.window_snapshot.return_value)
        w.on_event("app",dict(which="chrome",generation=2))
        w.goto(2)
        self.choose(REFERENCE)
        self.record(w.actual)
        self.choose("chrome")
        self.record(w.actual)
        w.goto(0)
        w.refresh_observation()
        self.assertEqual(set(w.manual),{REFERENCE,"chrome"})
        w.session.window_snapshot.return_value=frozenset({(10,102)})
        w.refresh_observation()
        self.assertEqual(set(w.manual),{REFERENCE})
        self.assertEqual(set(w.sample_bindings),{REFERENCE})
        w.goto(2)
        self.choose("chrome")
        self.record(w.actual)
        w.session.window_snapshot.return_value=False
        w.refresh_observation()
        self.assertNotIn("chrome",w.manual)
        self.assertIn("仍有未验证项",[v.text() for v in w.scroll.widget().findChildren(QLabel)])

    def test_unknown_required_items_do_not_pass(self):
        for key in SAMPLE_NAMES:
            values = dict.fromkeys(sample_fields(key), "ok")
            for field in values:
                unknown = dict(values, **{field: "unknown"})
                self.assertIn("未验证", evaluate(self.w.last_env, unknown, True, key)[0])
            for row in self.w.last_env:
                self.assertIn("未验证", evaluate([row], values, True, key)[0])

    @patch("claude_net.assessment.QMessageBox.warning")
    def test_reopened_target_rejects_old_dialog_and_keeps_other_samples(self, warning):
        w = self.w
        w.on_event("app", dict(which="chrome", generation=2))
        w.on_event("app", dict(which="gpt_chrome", generation=2))
        w.goto(2)
        self.choose(REFERENCE)
        self.record(w.actual)
        self.choose("chrome")
        self.record(w.actual)
        dialog = Review(w)
        dialog.inputs[0].setText("8.8.8.8")
        w.on_event("app_closed", dict(which="chrome", generation=2))
        self.assertEqual(set(w.manual), {REFERENCE})
        w.on_event("app", dict(which="chrome", generation=2))
        self.choose("chrome")
        dialog.submit()
        warning.assert_called_once()
        self.assertEqual(dialog.result(), QDialog.Rejected)
        self.assertFalse(dialog.inputs[0].text())
        self.assertEqual(set(w.manual), {REFERENCE})
        w.on_event("lost", dict(message="测试中断", generation=2))
        self.assertFalse(w.manual)

    @patch("claude_net.assessment.QMessageBox.warning")
    def test_route_or_selection_change_during_dialog(self, warning):
        w = self.w
        if MAC:
            w.on_event("app", dict(which="chrome", generation=2))
        w.goto(2)
        for attr, changed in (("port", 51822), ("route_token", object()), ("exit_generation", 3),
                              ("pending_account", "other"), ("mode", "stopping"), ("account_id", "other")):
            with self.subTest(attr=attr):
                dialog = Review(w)
                with patch.object(w, attr, changed):
                    dialog.submit()
                self.assertEqual(dialog.result(), QDialog.Rejected)
        dialog = Review(w)
        w.session.is_verified.return_value = False
        dialog.submit()
        self.assertEqual(dialog.result(), QDialog.Rejected)
        w.session.is_verified.assert_called_with(2, 51821)
        self.assertEqual(warning.call_count, 7)
        self.assertFalse(w.manual)

    def test_reused_port_old_rows_and_snapshots_are_inert(self):
        w = self.w
        w.goto(3)
        connection = dict(id="same", host="example.invalid", network="tcp", rule="Match",
                          download=0, upload=0)
        snap = dict(port=w.port, generation=2, stamp=1, payload={"connections": [connection]})
        w.on_event("snapshot", snap)
        w.conn_table.selectRow(0)
        reload = next(b for b in w.scroll.widget().findChildren(QPushButton) if b.text()=="刷新")
        for event in ("snapshot", "snapshot_unavailable"):
            for invalid in (dict(generation=1), dict(port=51822), dict(generation=None), dict(port=None)):
                w.on_event(event, dict(snap, stamp=2, payload={}, **invalid))
                self.assertEqual(w.metrics, snap["payload"])
        for attr, changed in (("route_token", object()), ("exit_generation", 3), ("port", 51822)):
            with patch.object(w, attr, changed):
                w.disconnect_selected()
                reload.click()
        w.session.request.assert_not_called()
        w.exit_generation = 3
        w.on_event("snapshot", dict(snap, generation=3, stamp=3))
        self.assertFalse(w.conn_table.selectedItems())
        w.disconnect_selected()
        w.session.request.assert_not_called()
        w.session.request.side_effect = ValueError("切换中")
        w.poll_connections()
        w.session.request.assert_called_once_with("refresh", generation=3)
        w.conn_table.selectRow(0)
        w.disconnect_selected()
        w.session.request.assert_called_with(("disconnect", w.port, "same"), generation=3)
        w.on_event("snapshot_unavailable", dict(generation=3, port=w.port))
        self.assertEqual(w.conn_table.rowCount(), 0)
