"""Service navigation uses the current account, without opening or starting a route."""
import os
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton, QScrollArea

from claude_net import desktop
from claude_net.model import make_account
from claude_net.window import MainWindow


class MemoryStore:
    def __init__(self, data):
        self.data = deepcopy(data)

    def load(self):
        return deepcopy(self.data)

    def save(self, data):
        self.data = deepcopy(data)


class Sidebar(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"LOCALAPPDATA": tmp}))
        for name, exe in (("chrome_executable", "chrome.exe"), ("edge_executable", "msedge.exe")):
            self.enterContext(patch.object(desktop, name, return_value=Path(tmp) / exe))
        sub = dict(id="c"*32, name="测试订阅", nodes=[], source="file", value="")
        a = make_account("A", sub["id"], "HTTPS", "a.example.invalid", 443, "", "", "1.1.1.1")
        b = make_account("B", sub["id"], "HTTPS", "b.example.invalid", 443, "", "", "8.8.8.8")
        a.update(target="desktop", service_targets={"Claude":"desktop", "Google":"antigravity", "OpenAI":"gpt_app"})
        b.update(target="gemini_web", service_targets={"Claude":"chrome", "Google":"gemini_web", "OpenAI":"gpt_chrome"})
        self.a, self.b = a, b
        self.store = MemoryStore(dict(accounts=[a, b], selected=a["id"], subscriptions=[sub]))
        w = self.w = MainWindow(self.store)
        self.addCleanup(self.close)
        w.setAttribute(Qt.WA_ShowWithoutActivating, True)
        w.show()
        self.qt.processEvents()

    def close(self):
        w = self.w
        w.mode, w.busy, w.closing, w.pending_account = "idle", False, False, None
        w.route_token = None
        w.force_exit = True
        w.close()
        w.deleteLater()
        QApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def services(self):
        if self.w.navindex != 0:return {}
        return {key:self.w.scroll.widget().findChild(QPushButton, "group_"+key) for key in self.w.services}

    def selected_services(self):
        return [name for name, button in self.services().items() if button.isChecked()]

    def click_service(self, service):
        self.services()[service].click()
        self.qt.processEvents()

    def test_each_shortcut_opens_the_protection_page_with_the_saved_target_and_one_highlight(self):
        w = self.w
        self.assertEqual(w.navindex, 0)
        self.assertEqual(self.selected_services(), ["Claude"])
        self.assertEqual(set(self.services()), {"OpenAI", "Claude", "Google"})
        for k, title in (("OpenAI", "ChatGPT"), ("Claude", "Claude"), ("Google", "Gemini")):
            item = self.services()[k]
            self.assertEqual(item.objectName(), "group_" + k)
            self.assertIn(title, item.text())
            self.assertIs(w.findChild(QPushButton, item.objectName()), item)
        with patch.object(w, "start") as start, patch.object(w, "session") as session:
            session.active = False
            for service in ("OpenAI", "Google", "Claude", "Claude"):
                self.click_service(service)
                self.assertEqual(w.navindex, 0)
                self.assertEqual(self.selected_services(), [service])
                self.assertEqual(w.selected()["target"], self.a["service_targets"][service])
            start.assert_not_called()
            session.start.assert_not_called()
            session.stop.assert_not_called()
            session.request.assert_not_called()
        for page in (2, 7):
            w.nav[page].click()
            self.assertEqual(w.navindex, page)
            self.assertEqual(self.selected_services(), [])
            w.nav[0].click()
            self.click_service("OpenAI")

    def test_active_route_stays_in_place_and_preferences_do_not_cross_accounts(self):
        w = self.w
        token = object()
        with patch.object(w, "start") as start, patch.object(w, "stop_line") as stop, patch.object(w, "session") as session:
            session.active = True
            w.mode, w.route_token, w.account_id, w.port = "up", token, self.a["id"], 23456
            w.app_open = {"desktop"}
            self.click_service("Google")
            self.assertEqual(w.selected()["target"], "antigravity")
            self.assertEqual((w.mode, w.port, w.account_id, w.app_open), ("up", 23456, self.a["id"], {"desktop"}))
            self.assertIs(w.route_token, token)
            for call in (start, stop, session.start, session.stop, session.request):
                call.assert_not_called()
        self.assertEqual(self.store.load()["accounts"][1], self.b)
        w.mode, w.route_token, w.app_open = "idle", None, set()
        first = self.store.load()["accounts"][0]
        w.switch(self.b["id"])
        self.click_service("OpenAI")
        self.assertEqual(w.selected()["target"], "gpt_chrome")
        self.click_service("Claude")
        self.assertEqual(w.selected()["target"], "chrome")
        stored = self.store.load()["accounts"]
        self.assertEqual(stored[0], first)
        for original, updated in zip((self.a, self.b), stored):
            for field in ("id", "sub", "front", "route", "residential", "expected"):
                self.assertEqual(updated[field], original[field])
        w.switch(self.a["id"])
        self.click_service("OpenAI")
        self.assertEqual(w.selected()["target"], "gpt_app")

    def test_sidebar_follows_changes_made_on_the_protection_page(self):
        w = self.w
        self.click_service("Claude")
        self.assertTrue(w.change_target("gemini_chrome"))
        self.assertEqual(self.selected_services(), ["Google"])
        self.assertTrue(w.change_target("gpt_web"))
        self.assertEqual(self.selected_services(), ["OpenAI"])
        self.click_service("Google")
        self.assertEqual(w.selected()["target"], "gemini_chrome")

    def test_shortcuts_are_inert_while_an_operation_or_shutdown_is_pending(self):
        w = self.w
        for attr, value in (("busy", True), ("closing", True), ("pending_account", self.b["id"]),
                            ("mode", "testing"), ("mode", "stopping"), ("mode", "stop_failed"), ("mode", "lost")):
            with self.subTest(attr=attr, value=value):
                initial = getattr(w, attr)
                setattr(w, attr, value)
                try:
                    w.draw()
                    for button in self.services().values():
                        self.assertFalse(button.isEnabled())
                        button.click()
                    self.assertEqual(w.navindex, 0)
                    self.assertEqual(w.selected()["target"], "desktop")
                    self.assertEqual(self.selected_services(), ["Claude"])
                finally:
                    setattr(w, attr, initial)
                    w.draw()
        self.assertTrue(all(b.isEnabled() for b in self.services().values()))

    def test_only_six_destinations_and_network_children_keep_parent_highlight(self):
        w = self.w
        self.assertEqual([b.text().strip() for b in w.nav.values()],
                         ["概览","账号管理","网络配置","环境检测","AI 代充与中转站","使用教程"])
        for page in (5, 6, 11, 4, 3):
            w.goto(page)
            self.assertEqual(w.navindex,page)
            self.assertEqual([i for i,b in w.nav.items() if b.isChecked()],[5])

    def test_every_sidebar_control_is_reachable_at_the_minimum_window_size(self):
        w = self.w
        w.resize(w.minimumSize())
        self.qt.processEvents()
        for button in w.nav.values():
            self.assertTrue(button.isVisible())
            for point in (button.rect().topLeft(), button.rect().bottomRight()):
                self.assertTrue(w.rect().contains(button.mapTo(w, point)))
        self.assertIsNotNone(w.scroll.widget().findChild(QPushButton,"openSettings"))
        QTest.mouseClick(self.services()["OpenAI"], Qt.LeftButton)
        self.assertEqual(w.navindex,0)
        self.assertEqual(self.selected_services(),["OpenAI"])
