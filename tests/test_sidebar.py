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

    def selected_services(self):
        return [name for name, button in self.w.service_nav.items() if button.isChecked()]

    def click_service(self, service):
        self.w.service_nav[service].click()
        self.qt.processEvents()

    def test_each_shortcut_opens_the_protection_page_with_the_saved_target_and_one_highlight(self):
        w = self.w
        self.assertEqual(w.navindex, 7)
        self.assertEqual(self.selected_services(), [])
        self.assertEqual(set(w.service_nav), {"OpenAI", "Claude", "Google"})
        for k, title in (("OpenAI", "ChatGPT"), ("Claude", "Claude"), ("Google", "Gemini")):
            item = w.service_nav[k]
            self.assertEqual(item.objectName(), "sideService_" + k)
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
                    for button in w.service_nav.values():
                        self.assertFalse(button.isEnabled())
                        button.click()
                    self.assertEqual(w.navindex, 7)
                    self.assertEqual(w.selected()["target"], "desktop")
                    self.assertEqual(self.selected_services(), [])
                finally:
                    setattr(w, attr, initial)
                    w.draw()
        self.assertTrue(all(b.isEnabled() for b in w.service_nav.values()))

    def test_network_tools_are_expanded_in_original_order_and_can_be_collapsed(self):
        w = self.w
        indexes = (6, 5, 4, 3, 1)
        tools = [w.nav[index] for index in indexes]
        self.assertEqual([b.text().strip() for b in tools], ["Clash 配置", "代理", "规则", "连接", "概览"])
        self.assertTrue(w.tools_group.isChecked())
        self.assertTrue(all(b.isVisible() for b in tools))
        positions = [b.mapTo(w, QPoint(0,0)).y() for b in tools]
        self.assertTrue(all(a < b for a,b in zip(positions, positions[1:])))
        w.tools_group.click()
        self.assertFalse(w.tools_group.isChecked())
        self.assertTrue(all(b.isHidden() for b in tools))
        self.assertEqual(w.navindex, 7)
        w.goto(4)
        self.assertEqual(w.navindex, 4)
        self.assertTrue(w.tools_group.isChecked())
        self.assertTrue(all(b.isVisible() for b in tools))
        w.tools_group.click()
        w.tools_group.click()
        self.assertTrue(all(b.isVisible() for b in tools))

    def test_every_sidebar_control_is_reachable_at_the_minimum_window_size(self):
        w = self.w
        w.resize(w.minimumSize())
        self.qt.processEvents()
        scroller = w.sidebar_scroll
        self.assertIsInstance(scroller, QScrollArea)
        self.assertIsNot(scroller, w.scroll)
        self.assertEqual(scroller.horizontalScrollBar().maximum(), 0)
        viewport = scroller.viewport()
        visible_buttons = [b for b in [*w.service_nav.values(), *w.nav, w.tools_group] if b.isVisible()]
        self.assertIn(w.nav[9], visible_buttons)
        self.assertTrue(viewport.isAncestorOf(w.nav[1]))
        for button in visible_buttons:
            with self.subTest(name=button.text().strip()):
                if viewport.isAncestorOf(button):
                    scroller.ensureWidgetVisible(button, 0, 0)
                    self.qt.processEvents()
                    container = viewport
                else:
                    container = w
                for point in (button.rect().topLeft(), button.rect().bottomRight()):
                    self.assertTrue(container.rect().contains(button.mapTo(container, point)))
        # Scroll back from the bottom and activate a real control with a mouse click.
        first = w.service_nav["OpenAI"]
        if viewport.isAncestorOf(first):
            scroller.ensureWidgetVisible(first, 0, 0)
            self.qt.processEvents()
        QTest.mouseClick(first, Qt.LeftButton)
        self.assertEqual(w.navindex, 0)
        self.assertEqual(self.selected_services(), ["OpenAI"])
