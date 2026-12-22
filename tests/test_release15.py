"""Offline checks for the account layout and the two independent web routes."""
from datetime import datetime, timedelta
import os
import sys
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPoint, Qt, QUrl
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QStackedLayout, QWidget

from claude_net import webcheck as web
from claude_net.inline_panel import InlineHost, LinkedSite
from test_account_cards import example_state, open_window, close_window, settle, visible_cards


class LinkScope(unittest.TestCase):
    def test_relay_available_in_direct_page_only(self):
        dest = QUrl("https://aileader.work/pricing")
        self.assertTrue(web._inline_allowed(dest, 6, True))
        for idx in range(6):
            self.assertFalse(web._inline_allowed(dest, idx, True))
        for url in ("https://aileader.work.attacker.org", "https://aileader.work:444/",
                    "https://user@aileader.work/", "https://www.aileader.work/"):
            self.assertFalse(web._inline_allowed(QUrl(url), 6, True))
        with patch.dict(os.environ), patch("socket.getaddrinfo") as dns:
            web._configure_direct()
            dns.assert_not_called()
            self.assertIn("EXCLUDE aileader.work", os.environ["QTWEBENGINE_CHROMIUM_FLAGS"])
            web._configure(9011)
            self.assertNotIn("aileader.work", os.environ["QTWEBENGINE_CHROMIUM_FLAGS"])

    def test_public_guest_uses_only_confirmed_host(self):
        target = QUrl("https://support.example.org/help")
        self.assertTrue(web._public_link(target))
        for url in ("https://home.arpa/", "https://wpad.local/", "file:///C:/example",
                    "javascript:alert(1)", "data:text/plain,hello", "http://example.org/",
                    "https://12.1.2.3/", "https://127.1", "https://[::1]", "https://192.168.1.220/",
                    "https://user@example.org", "https://example.org:8443/", "https://example.org./",
                    "https://example.org/api/auth/session", "https://example.org/" + "a" * 8200):
            self.assertFalse(web._public_link(QUrl(url)), url[:50])
        for url in ("https://aileader.work", "https://www.xiaoxiaoge19top.men",
                    "https://support.example.org/api/auth/session", "https://another.example.org/"):
            self.assertFalse(web._inline_allowed(QUrl(url), 6, True, guest=target.host()))
        self.assertTrue(web._inline_allowed(target, 6, True, guest=target.host()))
        self.assertFalse(web._inline_allowed(target, 6, True))

    def test_guest_pins_a_public_address_and_refuses_mixed_dns(self):
        target = QUrl("https://support.example.org/path?private=yes")
        with patch.dict(os.environ), patch("socket.getaddrinfo") as dns:
            for invalid in ([], ["192.168.1.1"], ["1.1.1.1", "::1"], ["169.254.169.254"]):
                dns.return_value = [(None, None, None, None, (ip, 443)) for ip in invalid]
                with self.assertRaises(ValueError):
                    web._configure_direct(target)
            dns.return_value = [(None, None, None, None, ("1.1.1.1", 443))]
            web._configure_direct(target)
            flags = os.environ["QTWEBENGINE_CHROMIUM_FLAGS"]
            self.assertIn("MAP support.example.org 1.1.1.1, MAP * ~NOTFOUND", flags)
            self.assertNotIn("private", flags)
            self.assertNotIn("xiaoxiaoge", flags)
            self.assertNotIn("aileader", flags)

    def test_toolbar_ignores_arbitrary_url_commands(self):
        seq = b"back\nhome\nrelay\nhttps://other.org/\nrefresh\nclose\n"
        self.assertEqual(web._split_commands(b"", seq), ([b"back", b"home", b"relay", b"refresh", b"close"], b""))


class Layout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_service_choices_require_click_and_return_to_local_disclosure(self):
        w = open_window(example_state())
        self.addCleanup(close_window, w)
        w.resize(w.minimumSize())
        w.goto(8)
        if sys.platform == "darwin":
            self.assertIsNone(w.inline_host)
            page = w.scroll.widget()
            self.assertIn("推荐方可能获益", "".join(v.text() for v in page.findChildren(QLabel)))
            buttons = [b for b in page.findChildren(QPushButton) if b.text() == "复制网址"]
            self.assertEqual(len(buttons), 2)
            with patch("claude_net.inline_panel.QApplication.clipboard") as clipboard:
                for b, url in zip(buttons, (web.INLINE_SITES[web._DIRECT_SITE][1], web._RELAY_ENTRY)):
                    b.click()
                    clipboard.return_value.setText.assert_called_with(url)
                    self.assertIsNone(w.inline_host)
            return
        for entry, title in (("relay", "打开 Aileader"), ("home", "打开商店")):
            with self.subTest(entry=entry):
                settle()
                host = w.inline_host
                self.assertFalse(host.timer.isActive())
                self.assertTrue(host.isHidden())
                page = w.scroll.widget()
                self.assertEqual(w.scroll.horizontalScrollBar().maximum(), 0)
                self.assertEqual(w.scroll.verticalScrollBar().maximum(), 0)
                labels = [v.text() for v in page.findChildren(QLabel) if v.isVisible()]
                for text in ("本机直连", "第三方交易", "推荐关系", "推荐方可能获益"):
                    self.assertIn(text, "".join(labels))
                self.assertNotIn(web._RELAY, "".join(labels))
                self.assertNotIn("已附邀请码", labels)
                def find(text):
                    return next(b for b in page.findChildren(QPushButton) if b.text() == text and b.isVisible())
                with patch("claude_net.inline_panel.QApplication.platformName", return_value="windows"), \
                        patch("claude_net.inline_panel.InlineJob") as job, \
                        patch.object(host.proc, "start") as start:
                    job.return_value.name = "test"
                    job.return_value.finish.return_value = True
                    host.command(b"refresh")
                    host.start()
                    start.assert_not_called()
                    btn = find(title)
                    if entry == "relay":
                        QTest.mouseClick(btn, Qt.LeftButton)
                    else:
                        QTest.keyClick(btn, Qt.Key_Space)
                    settle()
                    self.assertTrue(host.isVisible())
                    self.assertEqual(w.scroll.horizontalScrollBar().maximum(), 0)
                    self.assertFalse(host.choose_service("home"))
                    start.assert_called_once()
                    self.assertEqual(host.proc.processEnvironment().value(web._SERVICE_ENV), entry)
                    QTest.mouseClick(find("返回服务页"), Qt.LeftButton)
                    self.assertTrue(host.closed)
                    self.assertIsNot(w.inline_host, host)
                    self.assertIsNone(w.inline_host.entry)

    def test_external_link_requires_confirmation_and_can_return(self):
        win = QWidget()
        win.setAttribute(Qt.WA_ShowWithoutActivating)
        self.addCleanup(win.close)
        stack = QStackedLayout(win)
        view = QWidget()
        stack.addWidget(view)
        pane = LinkedSite(stack, view)
        win.resize(650, 470)
        win.show()
        domain = ".".join(["a" * 59] * 4) + ".org"
        target = QUrl(f"https://{domain}/private?code=test")
        with patch.object(InlineHost, "start", autospec=True) as start:
            pane.offer(QUrl("file:///C:/secret"))
            self.assertIs(stack.currentWidget(), view)
            pane.offer(target)
            settle()
            self.assertNotIn("code", pane.address.text())
            self.assertIn(domain, pane.address.text().replace("\u200b", ""))
            self.assertLessEqual(win.width(), 650)
            self.assertLess(pane.enter.geometry().right(), pane.width())
            start.assert_not_called()
            QTest.mouseClick(pane.back, Qt.LeftButton)
            self.assertIs(stack.currentWidget(), view)
            self.assertFalse(pane.address.text())
            pane.offer(target)
            QTest.mouseClick(pane.enter, Qt.LeftButton)
            settle()
            start.assert_called_once()
            self.assertEqual(pane.host.guest, target)
            with patch.object(pane.host, "command") as command:
                self.assertTrue(pane.handle(b"refresh"))
                command.assert_called_once_with(b"refresh")
            host = pane.host
            self.assertTrue(pane.handle(b"back"))
            self.assertTrue(host.closed)
            self.assertIs(stack.currentWidget(), view)
            self.assertIsNone(pane.link)

    def test_cards_align_with_or_without_records_and_dates_edit_their_owner(self):
        data = example_state()
        data["accounts"][1]["service_times"] = {}
        data["accounts"][0]["tags"] = ["设计", "常用"]
        data["accounts"][0]["service_times"]["claude"]["reset"] = int(
            (datetime.now() + timedelta(hours=23, minutes=56)).timestamp())
        w = open_window(data)
        self.addCleanup(close_window, w)
        w.resize(1080, 790)
        settle()
        a, b = visible_cards(w)[:2]
        for field in ("resetStrip", "memberStrip", "cardTrend", "cardPrimary"):
            pair = [tile.findChild(QPushButton, field) for tile in (a, b)]
            self.assertEqual(*(button.mapTo(w, QPoint()).y() for button in pair))
        self.assertLess(a.reset_strip.geometry().right(), a.member_strip.x())
        self.assertEqual(tuple(w.nav), (0, 7, 5, 2, 8, 10))
        self.assertTrue(all(w.rect().contains(item.mapTo(w, item.rect().bottomRight())) for item in w.nav.values()))
        with patch.object(w, "edit_card_times") as edit:
            for tile, field in ((a, a.reset_strip), (b, b.member_strip)):
                QTest.mouseClick(field, Qt.LeftButton)
                edit.assert_called_with(tile.owner, tile.product)
        for width, height in ((1080, 790), (890, 650)):
            w.resize(width, height)
            settle()
            for field in (a.reset_strip, a.member_strip):
                for label in field.findChildren(QLabel):
                    if label.text() and label.isVisible():
                        self.assertGreaterEqual(label.contentsRect().height()+1, label.fontMetrics().height())
                        self.assertGreaterEqual(label.contentsRect().width()+1, label.fontMetrics().horizontalAdvance(label.text()))
            self.assertEqual(w.scroll.horizontalScrollBar().maximum(), 0)
            self.assertLess(a.primary.mapTo(w, a.primary.rect().bottomRight()).y(), height)
