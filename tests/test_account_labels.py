"""Offscreen tag interactions with a memory-only account store."""
import os
import unittest
from copy import deepcopy
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton, QWidget

from claude_net.account_labels import (
    MAX_LENGTH, MAX_TAGS, TagChips, TagEditor, TagManager, TagStrip, clean_tags, matches_tag,
)
from claude_net.theme import CSS, init_fonts


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setStyleSheet(CSS)
        self.state = {"selected": "a", "accounts": [
            {"id": "a", "name": "研发账号", "route": "chain", "tags": ["研发", "AI"]},
            {"id": "b", "name": "设计账号", "route": "subscription", "tags": ["ai", "设计"]},
            {"id": "c", "name": "新账号", "route": "residential"},
        ]}
        self.account_tag_filter = ""
        self.confirm = False
        self.writes = self.draws = 0

    def ask(self, message):
        self.question = message
        return self.confirm

    def save(self, mutator):
        draft = deepcopy(self.state)
        mutator(draft)
        self.state = draft
        self.writes += 1
        return True

    def draw(self):
        self.draws += 1


class AccountLabels(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        init_fonts(cls.app)

    def setUp(self):
        self.window = Window()
        self.accounts = self.window.state["accounts"]
        self.addCleanup(self.window.deleteLater)

    def show(self, widget, width=None):
        if width:
            widget.resize(width, widget.height())
            widget.setStyleSheet(CSS + widget.styleSheet())
        widget.show()
        self.app.processEvents()
        self.addCleanup(widget.close)
        return widget

    def test_normalization_and_filtering(self):
        values = [" A\tB ", "a b", "", "  研发 ", "研发", None, 5, "x" * (MAX_LENGTH + 1), "\x00"]
        self.assertEqual(clean_tags(values), ["A B", "研发"])
        self.assertEqual(clean_tags("标签"), [])
        self.assertEqual(len(clean_tags([str(i) for i in range(32)])), MAX_TAGS)
        for key, ids in [("", "abc"), (None, "c"), ("研发", "a"), ("ai", "ab")]:
            self.assertEqual("".join(a["id"] for a in self.accounts if matches_tag(a, key)), ids)

    def test_strip_counts_selection_overflow_and_resize(self):
        long = "长" * MAX_LENGTH
        self.accounts[0]["tags"] += [long, "图像", "音频", "课题", "文稿"]
        received = []
        strip = self.show(TagStrip(self.window, lambda: received.append(self.window.account_tag_filter)), 1250)
        self.assertFalse(strip.more.isVisible())
        self.assertIn("2", strip.filters["AI"].text())
        QTest.mouseClick(strip.filters[None], Qt.LeftButton)
        QTest.keyClick(strip.filters["研发"], Qt.Key_Space)
        self.assertEqual(received, [None, "研发"])
        strip.resize(300, 36)
        self.app.processEvents()
        self.assertEqual(strip.width(), 300)
        self.assertTrue(strip.more.isVisible())
        strip._fill_menu()
        next(a for a in strip.menu.actions() if long in a.text()).trigger()
        self.app.processEvents()
        self.assertEqual(received[-1], long)
        self.assertTrue(strip.filters[long].isVisible())
        self.assertIn("…", strip.filters[long].text())
        self.assertEqual(sum(p.isChecked() for p in strip.filters.values()), 1)
        self.assertLess(strip.manage.geometry().right(), strip.width())
        strip.select("")
        strip.resize(1250, 36)
        self.app.processEvents()
        self.assertFalse(strip.more.isVisible())
        self.assertEqual(received[-1], "")
        self.assertEqual(self.window.writes, 0)

    def test_click_empty_chip_add_first_and_cancel_draft(self):
        for account in self.accounts:
            account.pop("tags", None)
        chips = self.show(TagChips(self.window, "c"), 200)
        add = chips.findChild(QPushButton, "tagChip")
        self.assertIn("添加标签", add.text())

        def create():
            dialog = self.app.activeModalWidget()
            dialog.entry.setText(" 项目 A ")
            QTest.keyClick(dialog.entry, Qt.Key_Return)
            if dialog.isVisible():
                dialog.entry.setText("第二组")
                dialog.submit()

        QTimer.singleShot(0, create)
        QTest.mouseClick(add, Qt.LeftButton)
        self.assertEqual(self.window.state["accounts"][2]["tags"], ["项目 A", "第二组"])
        self.assertEqual((self.window.writes, self.window.draws), (1, 1))
        editor = self.show(TagEditor(self.window, self.window.state["accounts"][2]))
        QTest.keyClick(editor.checks["第二组"], Qt.Key_Space)
        QTest.keyClick(editor, Qt.Key_Escape)
        self.assertEqual(self.window.writes, 1)

    def test_chip_overflow_and_editor_limits(self):
        self.accounts[0]["tags"] = ["研发", "长" * MAX_LENGTH, "A&B"]
        chips = self.show(TagChips(self.window, "a"), 206)
        pills = chips.findChildren(QPushButton, "tagChip")
        self.assertEqual(len(pills), 3)
        self.assertEqual(pills[0].text(), "研发")
        self.assertIn("…", pills[1].text())
        self.assertEqual(pills[2].text(), "+1")
        self.assertIn("A&amp;B", pills[2].toolTip())
        self.assertLess(pills[2].geometry().right(), chips.width())
        editor = self.show(TagEditor(self.window, self.accounts[2]))
        editor.entry.setText("过" * (MAX_LENGTH + 1))
        editor.submit()
        self.assertTrue(editor.shell.error.isVisible())
        self.assertEqual(self.window.writes, 0)
        QTest.mouseClick(editor.checks["研发"], Qt.LeftButton)
        for name in ["研发", *map(str, range(MAX_TAGS - 1))]:
            editor.entry.setText(name)
            self.assertTrue(editor.add_tag())
        self.assertFalse(editor.checks["ai"].isEnabled())
        editor.entry.setText("溢出")
        self.assertFalse(editor.add_tag())
        QTest.keyClick(editor.checks["研发"], Qt.Key_Space)
        self.assertTrue(editor.checks["ai"].isEnabled())
        editor.submit()
        self.assertEqual(self.window.state["accounts"][2]["tags"], [*map(str, range(MAX_TAGS - 1)), "溢出"])

    def test_manager_confirm_rename_delete_and_save_failure(self):
        self.window.account_tag_filter = "AI"
        original = deepcopy(self.window.state)
        dialog = self.show(TagManager(self.window))
        dialog.listing.setCurrentRow(1)
        dialog.entry.setText("设计")
        dialog.rename()
        self.assertTrue(dialog.shell.error.isVisible())
        dialog.entry.setText("智能")
        dialog.rename()
        self.assertIn("2 个账号", self.window.question)
        self.assertEqual(self.window.writes, 0)
        self.window.confirm = True
        with patch.object(self.window, "save", return_value=False):
            dialog.rename()
        self.assertTrue(dialog.isVisible())
        self.assertEqual(self.window.account_tag_filter, "AI")
        dialog.rename()
        self.assertEqual(self.window.account_tag_filter, "智能")
        original["accounts"][0]["tags"][1] = original["accounts"][1]["tags"][0] = "智能"
        self.assertEqual(self.window.state, original)
        dialog = self.show(TagManager(self.window))
        dialog.listing.setCurrentRow(1)
        self.window.confirm = False
        dialog.remove()
        self.assertEqual(self.window.state, original)
        self.window.confirm = True
        dialog.remove()
        self.assertEqual(self.window.account_tag_filter, "")
        original["accounts"][0]["tags"].pop(1)
        original["accounts"][1]["tags"].pop(0)
        self.assertEqual(self.window.state, original)


if __name__ == "__main__":
    unittest.main()
