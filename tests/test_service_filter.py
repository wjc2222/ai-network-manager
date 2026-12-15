"""Filter the account directory by the launch target, independently of quota views."""
import unittest
from copy import deepcopy
from unittest.mock import patch

from test_account_cards import close_window, example_state, open_window, positions, settle, visible_cards
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QPushButton, QStyle, QStyleOptionComboBox

from claude_net.account_directory import AccountDirectory


class ServiceFilter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        state = example_state()
        state["accounts"][0]["target"] = "gpt_app"
        self.w = open_window(state)
        self.addCleanup(close_window, self.w)

    @property
    def directory(self):
        return self.w.scroll.widget().findChild(AccountDirectory)

    def assert_cards(self, *indices):
        accounts = self.w.state["accounts"]
        self.assertEqual([tile.owner for tile in visible_cards(self.w)], [accounts[i]["id"] for i in indices])

    def test_options_follow_default_target_even_after_changing_quota_view(self):
        services = self.directory.findChild(QComboBox, "accountServiceFilter")
        self.assertEqual([(services.itemText(i), services.itemData(i)) for i in range(services.count())],
                         [("全部应用", ""), ("ChatGPT", "gpt"), ("Claude", "claude"),
                          ("Gemini", "gemini"), ("反重力", "antigravity")])
        self.assertEqual(services.currentIndex(), 0)
        first = visible_cards(self.w)[0]
        first.selector.setCurrentIndex(first.selector.findData("gemini"))
        for index, owner in enumerate((0, 3, 1, 2), 1):
            services.setCurrentIndex(index)
            self.assert_cards(owner)
        services.setCurrentIndex(1)
        self.w.draw()
        settle()
        self.assertEqual(self.directory.services.currentData(), "gpt")
        self.assert_cards(0)
        self.assertEqual(visible_cards(self.w)[0].selector.currentData(), "gemini")

    def test_missing_target_uses_global_target_then_desktop(self):
        del self.w.state["accounts"][3]["target"]
        self.w.state["target"] = "gpt_chrome"
        self.w.draw()
        settle()
        self.directory.services.setCurrentIndex(1)
        self.assert_cards(0, 3)
        del self.w.state["target"]
        self.w.draw()
        settle()
        self.assert_cards(0)
        self.directory.services.setCurrentIndex(2)
        self.assert_cards(3)

    def test_intersection_keyboard_and_clear_all(self):
        page = self.directory
        self.w.activateWindow()
        settle()
        page.routes.setCurrentIndex(page.routes.findData("chain"))
        page.services.setFocus()
        QTest.keyClick(page.services, Qt.Key_Down)
        self.assert_cards(0)
        page.search.setText("sTuDiO")
        self.assert_cards()
        self.assertEqual(page.count_label.text(), "0 / 4")
        QTest.keyClick(page.services, Qt.Key_F, Qt.ControlModifier)
        self.assertEqual(page.search.selectedText(), "sTuDiO")
        QTest.keyClick(page.search, Qt.Key_Escape)
        self.assertEqual((page.search.text(), page.services.currentData(), page.routes.currentData()),
                         ("", "gpt", "chain"))
        self.assert_cards(0)
        page.search.setText("设计")
        page.routes.setCurrentIndex(page.routes.findData("subscription"))
        self.assert_cards()
        settle()
        clear = next(b for b in page.empty.findChildren(QPushButton) if b.text() == "清除筛选")
        self.assertTrue(clear.isVisible())
        QTest.mouseClick(clear, Qt.LeftButton)
        self.assertEqual((self.w.account_search, self.w.account_service_filter, self.w.account_route_filter),
                         ("", "", ""))
        self.assert_cards(0, 1, 2, 3)
        self.assertEqual(page.count_label.text(), "4")
        self.assertFalse(page.empty.isVisible())

    def test_new_account_clears_existing_filters(self):
        page = self.directory
        page.search.setText("设计")
        page.services.setCurrentIndex(1)
        page.routes.setCurrentIndex(page.routes.findData("chain"))
        new = deepcopy(self.w.state["accounts"][1])
        new.update(id="5" * 32, name="新增账号")
        with patch("claude_net.window.SetupWizard") as form, patch.object(self.w, "usable_profile", return_value=True):
            form.return_value.exec.return_value = QDialog.Accepted
            form.return_value.launch_after = False
            form.return_value.imported_subscriptions = []
            form.return_value.result_data = new
            self.w.account_form()
            self.assertEqual(self.w.navindex, 0)
            self.w.goto(7)
        settle()
        self.assert_cards(0, 1, 2, 3, 4)
        self.assertEqual(self.w.state["selected"], new["id"])

    def test_toolbar_fits_minimum_and_two_column_windows(self):
        page = self.directory
        for width, height, columns in ((890, 650, 1), (1080, 790, 2)):
            with self.subTest(width=width):
                self.w.resize(width, height)
                settle()
                self.assertEqual(len({point.x() for point in positions(self.w)}), columns)
                self.assertEqual(self.w.scroll.horizontalScrollBar().maximum(), 0)
                self.assertLess(page.search.geometry().right(), page.services.x())
                self.assertLess(page.services.geometry().right(), page.routes.x())
                for combo in (page.services, page.routes):
                    option = QStyleOptionComboBox()
                    combo.initStyleOption(option)
                    field = combo.style().subControlRect(QStyle.CC_ComboBox, option,
                                                         QStyle.SC_ComboBoxEditField, combo)
                    for i in range(combo.count()):
                        self.assertGreaterEqual(field.width(), combo.fontMetrics().horizontalAdvance(combo.itemText(i)))


if __name__ == "__main__":
    unittest.main()
