"""Exercise offline help with a QWidget host, without a store, session or WebEngine."""
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication, QDialog, QLabel, QLineEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from claude_net import guide
from claude_net.theme import CSS, label, row


class Host(guide.GuideMixin, QWidget):
    def __init__(self):
        super().__init__()
        self.setStyleSheet(CSS)
        self.destinations = []
        self.layout = QVBoxLayout(self)
        self.tutorial()
        self.layout.addStretch()

    def heading(self, title, action):
        self.layout.addLayout(row(label(title, "title"), None, action))

    def goto(self, index):
        self.destinations.append(index)


class GuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.host = Host()
        self.host.resize(580, 490)
        self.host.show()
        self.app.processEvents()
        self.addCleanup(self.host.deleteLater)
        self.addCleanup(self.host.close)

    def visible(self):
        self.app.processEvents()
        return {w.property("topic"): w for w in self.host.findChildren(QPushButton, "guideTile")
                if w.isVisible()}

    def test_index_and_category_search(self):
        tiles = self.visible()
        self.assertEqual(set(tiles), set(guide.TOPICS))
        for tile in tiles.values():
            for item in tile.findChildren(QLabel):
                self.assertGreaterEqual(item.width(), item.sizeHint().width())
                self.assertGreaterEqual(item.height(), item.sizeHint().height())
        tabs = {w.text(): w for w in self.host.findChildren(QPushButton, "guideCategory")}
        tabs["应用登录"].click()
        self.assertEqual(set(self.visible()), {"claude", "gemini", "chatgpt"})
        search = self.host.findChild(QLineEdit, "guideSearch")
        search.setText("  GOOGLE   授权 ")
        self.assertEqual(set(self.visible()), {"gemini"})
        search.setText("webrtc")
        self.assertFalse(self.visible())
        tabs["全部"].click()
        self.assertEqual(set(self.visible()), {"checks"})
        QTest.mouseClick(self.visible()["checks"], Qt.LeftButton)
        dialog = self.host.findChild(QDialog, "guideDetail")
        self.assertTrue(dialog.isVisible())
        QTest.keyClick(dialog, Qt.Key_Escape)
        self.assertEqual(search.text(), "webrtc")
        self.assertFalse(self.host.destinations)

    def test_form_retains_input_and_cannot_navigate_away(self):
        form = QDialog(self.host)
        field = QLineEdit(form)
        field.setText("未保存的输入")
        form.open()
        dialog = self.host.open_guide("subscription", parent=form)
        self.assertIs(dialog.parent(), form)
        self.assertIsNone(dialog.findChild(QPushButton, "guideDestination"))
        next(b for b in dialog.findChildren(QPushButton) if b.text() == "返回配置").click()
        self.assertTrue(form.isVisible())
        self.assertEqual(field.text(), "未保存的输入")
        self.assertFalse(self.host.destinations)
        form.reject()

    def test_direct_service_requires_explicit_navigation(self):
        dialog = self.host.open_guide("shop")
        details = "".join(w.text() for w in dialog.findChildren(QLabel))
        terms = (("复制网址", "固定邀请码") if sys.platform == "darwin" else ("本机网络直连", "固定邀请链接"))
        for term in (*terms, "推荐方可能获益"):
            self.assertIn(term, details)
        QTest.keyClick(dialog, Qt.Key_Return)
        self.assertFalse(dialog.isVisible())
        self.assertFalse(self.host.destinations)

    def test_topics_and_destinations_even_without_screenshots(self):
        expected = dict(start=0, account=7, subscription=6, residential=11, routes=5,
                        claude=0, gemini=0, chatgpt=0, checks=2, isolation=7, troubleshoot=9, shop=8)
        self.assertEqual(set(expected), set(guide.TOPICS))
        with patch.object(guide, "IMAGE_DIR", Path(__file__).parent / "missing-images"):
            for key, index in expected.items():
                with self.subTest(topic=key):
                    dialog = self.host.open_guide(key)
                    self.app.processEvents()
                    details = [w.text() for w in dialog.findChildren(QLabel)]
                    self.assertEqual(any("截图不可用" in text for text in details),
                                     any(step.image for step in guide.TOPICS[key].steps))
                    self.assertTrue(all(step.text in details for step in guide.TOPICS[key].steps))
                    self.assertEqual(dialog.findChild(QScrollArea).horizontalScrollBar().maximum(), 0)
                    dialog.findChild(QPushButton, "guideDestination").click()
                    self.assertEqual(self.host.destinations.pop(), index)

    def test_every_topic_has_full_resolution_runtime_screens(self):
        from PySide6.QtGui import QImageReader
        linked = set()
        for key, topic in guide.TOPICS.items():
            captures = [step.image for step in topic.steps if step.image]
            if sys.platform != "darwin" or key != "shop":
                self.assertTrue(captures, key)
            for name in captures:
                image = QImageReader(str(guide.IMAGE_DIR / (name + ".png")))
                self.assertTrue(image.canRead(), name)
                self.assertGreaterEqual(image.size().width(), 450, name)
                linked.add(name)
        available = {p.stem for p in guide.IMAGE_DIR.glob("*.png")}
        if sys.platform == "darwin":
            available -= {"services", "external", "gemini", "google_login", "sites"}
        self.assertEqual(linked, available)

    def test_zoom_and_return(self):
        # Exercise image sizing independently of the version-specific tutorial captures.
        with patch.object(guide, "IMAGE_DIR", Path(__file__).resolve().parents[1] / "docs" / "images"):
            dialog = self.host.open_guide("account")
        self.app.processEvents()
        preview = dialog.findChild(QPushButton, "guideImage")
        self.assertGreater(preview.iconSize().height(), 150)
        QTest.mouseClick(preview, Qt.LeftButton)
        viewer = dialog.findChild(QDialog, "guideZoom")
        self.assertTrue(viewer.isVisible())
        picture = viewer.findChild(QScrollArea).widget()
        self.assertGreater(picture.pixmap().height(), preview.iconSize().height())
        QTest.keyClick(viewer, Qt.Key_Escape)
        self.assertTrue(dialog.isVisible())
        self.assertFalse(self.host.destinations)
