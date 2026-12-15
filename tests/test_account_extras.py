"""Offline account directory tests using an in-memory profile store."""
import unittest
from copy import deepcopy
from unittest.mock import patch

from test_account_cards import close_window, example_state, open_window, settle, visible_cards
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QPushButton, QWidget

from claude_net.account_directory import AccountDirectory
from claude_net.account_extras import AccountExtras
from claude_net.dialogs import AccountForm


class DirectoryExtras(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        state = example_state()
        state["accounts"][0].update(note="业务开发", avatar="violet", tags=["项目组"])
        self.w = open_window(state)
        self.addCleanup(close_window, self.w)

    @property
    def page(self):
        return self.w.scroll.widget().findChild(AccountDirectory)

    def test_note_search_and_avatar_are_independent_of_service_selection(self):
        self.page.search.setText("业务")
        card, = visible_cards(self.w)
        self.assertEqual(card.mark.text(), "设")
        card.selector.setCurrentIndex(card.selector.findData("gemini"))
        self.assertEqual(card.mark.text(), "设")
        self.assertIn("业务开发", card.findChild(QLabel, "defaultClient").accessibleName())
        self.page.routes.setCurrentIndex(self.page.routes.findData("residential"))
        self.assertFalse(visible_cards(self.w))

    def test_shared_exit_uses_only_explicit_pins_even_when_filtered(self):
        self.page.search.setText("业务")
        card, = visible_cards(self.w)
        warning = card.findChild(QLabel, "sharedExit")
        self.assertIn("3 个账号", warning.text())
        self.assertNotIn(card.account["expected"], warning.toolTip() + warning.text())
        self.w.state["accounts"][0]["expected"] = "8.8.8.8"
        self.w.state["accounts"][2]["expected"] = "9.9.9.9"
        another = deepcopy(self.w.state["accounts"][1])
        another.update(id="f" * 32, name="自动选点")
        self.w.state["accounts"].append(another)
        self.w.account_search = ""
        self.w.draw()
        settle()
        self.assertFalse(self.page.findChildren(QLabel, "sharedExit"))

    def test_screenshot_mode_hides_identity_note_and_pin_including_accessibility(self):
        self.page.search.setText("业务")
        self.w.state["privacy"] = False
        self.page.findChild(QPushButton, "privacyToggle").click()
        settle()
        self.assertEqual(self.page.search.text(), "")
        card = visible_cards(self.w)[0]
        self.assertEqual(card.accessibleName(), "账号 01")
        for widget in (card, *card.findChildren(QWidget)):
            text = widget.text() if isinstance(widget, QLabel) else ""
            for secret in ("设计工作室", "业务开发", "1.1.1.1"):
                self.assertNotIn(secret, text + widget.toolTip() + widget.accessibleName())
        self.assertNotEqual(card.mark.text(), "设")
        self.page.search.setText("业务")
        self.assertFalse(visible_cards(self.w))
        self.page.search.setText("01")
        self.assertEqual(visible_cards(self.w), [card])

    def test_editor_checks_length_and_updates_only_owner_on_success(self):
        before = deepcopy(self.w.state)
        owner = before["accounts"][1]
        editor = AccountExtras(self.w, owner, owner["name"])
        editor.show()
        self.addCleanup(editor.close)
        editor.note.setText("甲" * 121)
        editor.submit()
        self.assertTrue(editor.shell.error.isVisible())
        editor.note.setText("  长期  ")
        next(b for b in editor.avatars.buttons() if b.property("avatar") == "jade").click()
        with patch.object(self.w, "save", return_value=False):
            editor.submit()
            self.assertTrue(editor.isVisible())
            self.assertEqual(self.w.state, before)
        editor.submit()
        owner.update(note="长期", avatar="jade")
        self.assertEqual(self.w.store.load(), before)
        self.assertFalse(editor.isVisible())

    def test_historical_exit_status_fits_next_to_a_long_unmasked_ip(self):
        self.w.resize(1080, 790)
        self.w.state["privacy"] = False
        self.w.selected().update(expected="199.111.222.123", exit_check={"result": "mismatch", "at": 1700000000})
        self.w.draw()
        settle()
        card = visible_cards(self.w)[0]
        self.assertIn("199.111.222.123", card.exit_pin.text())
        self.assertLess(card.exit_pin.geometry().right(), card.details.x())
        self.assertLess(card.details.geometry().right(), card.details.parentWidget().width())
        self.assertIn("上次出口不符", card.exit_status.text())
        self.assertIn(":", card.details.toolTip())

    def test_more_menu_copies_only_network_settings_to_a_fresh_draft(self):
        source = self.w.state["accounts"][2]
        source.update(note="测试", avatar="jade", tags=["测试组"],
                      service_times={"claude": {"reset": 1797000000}},
                      exit_check={"result": "passed", "at": 1797000000})
        self.w.draw()
        settle()
        card = visible_cards(self.w)[2]
        before = deepcopy(self.w.state)
        menu = card.findChild(QPushButton, "cardMore").menu()
        copy = next(item for item in menu.actions() if item.text() == "复制线路配置")
        with patch.object(AccountForm, "exec", lambda form: QDialog.Rejected):
            copy.trigger()
        self.assertEqual(self.w.state, before)
        drafts = []

        def accept(form):
            drafts.append(deepcopy(form.existing))
            form.name.setText("独立账号")
            form.submit()
            return form.result()

        with patch.object(AccountForm, "exec", accept), patch.object(self.w, "usable_profile", return_value=True):
            copy.trigger()
        draft, = drafts
        self.assertEqual(draft["name"], "")
        self.assertNotIn(draft["id"], {a["id"] for a in before["accounts"]})
        self.assertEqual(self.w.state["accounts"][:-1], before["accounts"])
        self.assertEqual(self.w.state["selected"], before["selected"])
        created = self.w.state["accounts"][-1]
        self.assertEqual(created["id"], draft["id"])
        for key in ("residential", "route", "expected"):
            self.assertEqual(created[key], source[key])
        for key in ("note", "avatar", "tags", "service_times", "exit_check", "route_samples", "service_targets"):
            self.assertNotIn(key, draft)
            self.assertNotIn(key, created)
