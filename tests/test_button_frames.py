"""Offscreen checks for rendered control frames and font changes on a small display."""
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

from test_account_cards import close_window, example_state, open_window, settle
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QPushButton, QStyle, QStyleOptionComboBox

from claude_net.account_extras import AccountExtras
from claude_net.entitlements import TimesDialog
from claude_net.theme import FONT_OPTIONS, init_fonts


class ButtonFrames(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"LOCALAPPDATA": tmp}))
        data = example_state()
        data["accounts"][0]["tags"] = ["工作"]
        self.window = open_window(data)
        self.addCleanup(init_fonts, self.app)
        self.addCleanup(close_window, self.window)
        self.window.resize(890, 650)

    def assert_frame(self, control):
        # Sample away from rounded corners and allow gaps in dashed outlines.
        image = control.grab().toImage()
        scale = image.devicePixelRatio()
        mid = image.width() // 2
        inset = round(3 * scale)
        self.assertTrue(any(image.pixelColor(x, 0) != image.pixelColor(x, inset)
                            for x in range(mid - 4, mid + 5)))

    def check_buttons(self, host):
        settle()
        for control in host.findChildren(QPushButton):
            if control.isVisible() and control.window() == host:
                with self.subTest(name=control.objectName() or control.property("kind")):
                    control.clearFocus()
                    control.setAttribute(Qt.WA_UnderMouse, False)
                    self.assert_frame(control)

    def test_resting_toolbar_sidebar_cards_and_dialog_actions(self):
        w = self.window
        for page in (7, 0, 5, 6, 11, 4, 3, 1, 2, 9, 10):
            w.goto(page)
            self.check_buttons(w)
            self.assertEqual(w.scroll.horizontalScrollBar().maximum(), 0)
        owner = w.selected()
        for dialog in (AccountExtras(w, owner, owner["name"]),
                       TimesDialog(w, "claude", owner["service_times"]["claude"])):
            dialog.show()
            self.check_buttons(dialog)
            dialog.reject()

    def test_date_arrow_opens_calendar(self):
        w = self.window
        dialog = TimesDialog(w, "claude", w.selected()["service_times"]["claude"])
        self.addCleanup(dialog.reject)
        dialog.show()
        settle()
        edit = dialog.edits["reset"]
        self.assert_frame(edit)
        QTest.mouseClick(edit, Qt.LeftButton, pos=QPoint(edit.width() - 17, edit.height() // 2))
        self.assertTrue(edit.calendarWidget().isVisible())
        QTest.keyClick(edit.calendarWidget(), Qt.Key_Escape)

    def test_tool_focus_press_and_disabled_states_keep_the_frame(self):
        w = self.window
        w.activateWindow()
        settle()
        tool = w.scroll.widget().findChild(QPushButton, "privacyToggle")
        w.nav[7].setFocus()
        normal = tool.grab().toImage()
        tool.setFocus(Qt.TabFocusReason)
        focused = tool.grab().toImage()
        self.assertNotEqual(normal, focused)
        self.assert_frame(tool)
        QTest.mousePress(tool, Qt.LeftButton)
        self.assertNotEqual(focused, tool.grab().toImage())
        self.assert_frame(tool)
        tool.setEnabled(False)
        QTest.mouseRelease(tool, Qt.LeftButton)
        self.assert_frame(tool)
        self.assertFalse(w.discreet)

    def test_font_selection_updates_existing_sidebar_and_new_page(self):
        w = self.window
        w.goto(9)
        installed = set(QFontDatabase.families())
        expected = {"system": "Segoe UI Variable", "yahei": "Microsoft YaHei UI", "noto": "Noto Sans SC"}
        if sys.platform == "darwin":
            expected = {"modern": "PingFang SC", "system": QFontDatabase.systemFont(QFontDatabase.GeneralFont).family()}
        for key in expected:
            with self.subTest(preference=key):
                picker = w.scroll.widget().findChild(QComboBox, "interfaceFont")
                picker.activated.emit(picker.findData(key))
                settle()
                picker = w.scroll.widget().findChild(QComboBox, "interfaceFont")
                self.assertEqual(picker.currentText(), FONT_OPTIONS[key])
                if expected[key] in installed:
                    for widget in (w.nav[7], picker):
                        self.assertEqual(widget.font().families()[0], expected[key])
                option = QStyleOptionComboBox()
                picker.initStyleOption(option)
                field = picker.style().subControlRect(QStyle.CC_ComboBox, option,
                                                       QStyle.SC_ComboBoxEditField, picker)
                self.assertGreaterEqual(field.width(), picker.fontMetrics().horizontalAdvance(picker.currentText()))
                self.assertEqual(w.scroll.horizontalScrollBar().maximum(), 0)
