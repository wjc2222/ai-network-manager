"""Offline first-account preselection and local name visibility."""
import os
import sys
import unittest
from copy import deepcopy
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QWidget

from claude_net.dialogs import AccountForm
from claude_net.model import (candidates, fingerprint, make_account, node_label, read_state, replace_subscription,
                              set_pending_front, validate_owners)
from claude_net.theme import CSS, init_fonts


def sample():
    subs = [{"id": k * 32, "name": k, "nodes": [
        {"name": f"alias-{k}", "type": "http", "server": f"{k}.example.invalid", "port": 443},
        {"name": "https://secret.invalid", "type": "http", "server": f"{k}.example.invalid", "port": 444},
    ]} for k in ("a", "b")]
    return {"accounts": [], "subscriptions": subs, "selected": "", "privacy": True}


class PendingFront(unittest.TestCase):
    def setUp(self):
        self.state = sample()
        self.sub = self.state["subscriptions"][1]
        self.sid = self.sub["id"]
        self.fp = fingerprint(self.sub["nodes"][0])
        set_pending_front(self.state, self.sid, self.fp)

    def test_read_and_validate_reject_stale_or_malformed_choices(self):
        store = Mock()
        store.load.return_value = deepcopy(self.state)
        self.assertEqual(read_state(store)["pending_front"], {"sub": self.sid, "front": self.fp})
        for pending in (None, [], {}, {"sub": self.sid}, {"sub": self.sid, "front": None},
                        {"sub": self.sid, "front": "", "extra": "x"},
                        {"sub": "a" * 32, "front": self.fp}, {"sub": "c" * 32, "front": ""}):
            store.load.return_value = dict(self.state, pending_front=pending)
            with self.subTest(pending=pending), self.assertRaises(ValueError):
                read_state(store)

    def test_invalid_change_leaves_previous_choice_intact(self):
        before = deepcopy(self.state)
        for sid, fp in (("a" * 32, self.fp), ("c" * 32, ""), (self.sid, [])):
            with self.assertRaises(ValueError):
                set_pending_front(self.state, sid, fp)
            self.assertEqual(self.state, before)
        self.state.update(accounts=[{"id": "d" * 32, "sub": self.sid}], selected="d" * 32)
        with self.assertRaises(ValueError):
            validate_owners(self.state)
        with self.assertRaises(ValueError):
            set_pending_front(self.state, self.sid, "")

    def test_refresh_allows_rename_and_protects_only_pinned_subscription(self):
        first, second = self.sub["nodes"]
        replace_subscription(self.state, self.sid, [second, dict(first, name="renamed")])
        replace_subscription(self.state, "a" * 32, [second])
        validate_owners(self.state)
        before = deepcopy(self.state)
        with self.assertRaisesRegex(ValueError, "预选"):
            replace_subscription(self.state, self.sid, [second])
        self.assertEqual(self.state, before)
        set_pending_front(self.state, self.sid, "")
        replace_subscription(self.state, self.sid, [second])
        validate_owners(self.state)

    def test_labels_keep_original_spelling_and_decline_obvious_credentials(self):
        name = "🇯🇵 Tokyo @VIP " + "MiXeD" * 22 + " | 02"
        self.assertEqual(node_label(name), name)
        self.assertEqual(len(node_label("a" * 160)), 150)
        for value in ("https://private.invalid", "a:b@private.invalid:8080", "password=secret",
                      "private.invalid:8080:user:secret", "malformed\ntext", "x\u007fy", " "):
            with self.subTest(value=value):
                self.assertEqual(node_label(value, "hidden"), "hidden")

    def test_alias_selection_scoped_to_fp_and_refresh_cannot_change_route(self):
        first, other = self.sub["nodes"]
        alias = dict(first, name="🇭🇰 HK @VIP")
        set_pending_front(self.state, self.sid, self.fp, first["name"])
        self.assertNotIn("front_alias", self.state["pending_front"])
        self.sub["nodes"].append(alias)
        for invalid in ("missing", other["name"], None):
            with self.assertRaises(ValueError):
                set_pending_front(self.state, self.sid, self.fp, invalid)
        with self.assertRaises(ValueError):
            set_pending_front(self.state, self.sid, "", alias["name"])
        set_pending_front(self.state, self.sid, self.fp, alias["name"])
        validate_owners(self.state)
        binding = self.state["pending_front"]
        self.assertEqual(binding["front_alias"], alias["name"])
        self.assertEqual(candidates(binding, self.sub), [alias])
        self.assertEqual(candidates({"front": self.fp}, self.sub), [first])
        self.assertEqual(candidates({}, self.sub), [first, other])
        replace_subscription(self.state, self.sid, [alias, first, other])
        self.assertEqual(binding["front_alias"], alias["name"])
        replace_subscription(self.state, self.sid, [dict(other, name=alias["name"]), first])
        self.assertNotIn("front_alias", binding)
        self.assertEqual(candidates(binding, self.sub), [first])
        self.assertEqual(binding["front"], self.fp)

    def test_alias_rename_preserves_pinned_account_history(self):
        first, other = self.sub["nodes"]
        self.sub["nodes"].append(dict(first, name="alias"))
        account = {"id": "d" * 32, "sub": self.sid, "front": self.fp, "front_alias": "alias",
                   "exit_check": {"at": 1797000000, "result": "passed"}}
        self.state.pop("pending_front")
        self.state.update(accounts=[account], selected=account["id"])
        replace_subscription(self.state, self.sid, [other, first, dict(first, name="renamed")])
        self.assertNotIn("front_alias", account)
        self.assertEqual(account["exit_check"]["result"], "passed")
        self.assertEqual(candidates(account, self.sub), [first])


class FirstAccountForm(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        init_fonts(cls.app)

    def setUp(self):
        self.host = QWidget()
        self.host.setStyleSheet(CSS)
        self.state = sample()
        self.sid = "b" * 32
        self.fp = fingerprint(self.state["subscriptions"][1]["nodes"][0])
        set_pending_front(self.state, self.sid, self.fp)

    def tearDown(self):
        self.host.close()
        self.host.deleteLater()
        self.app.processEvents()

    def form(self, existing=None):
        form = AccountForm(self.host, self.state, existing)
        form.show()
        self.app.processEvents()
        return form

    def test_new_chain_saves_the_actual_preselected_fingerprint(self):
        form = self.form()
        form.name.setText("QA")
        form.server.setText("home.example.invalid")
        form.ip.setText("1.1.1.1")
        form.submit()
        self.assertEqual(form.result(), QDialog.Accepted)
        self.assertEqual([form.result_data[k] for k in ("route", "sub", "front")],
                         ["chain", self.sid, self.fp])

    def test_preset_is_initial_only_and_cancel_does_not_consume_it(self):
        before = deepcopy(self.state)
        form = self.form()
        self.assertEqual((form.sub.currentData(), form.front.currentData()), (self.sid, self.fp))
        self.assertEqual(form.front.currentText(), "节点 01")
        form.sub.setCurrentIndex(0)
        form.sub.setCurrentIndex(1)
        self.assertEqual(form.front.currentData(), "")
        form.front.setCurrentIndex(1)
        form.route.setCurrentIndex(form.route.findData("subscription"))
        self.assertEqual(form.front.currentData(), "")
        form.route.setCurrentIndex(form.route.findData("residential"))
        self.assertFalse(form.front_eye.isVisible())
        form.reject()
        self.assertEqual(self.state, before)
        form = self.form()
        self.assertEqual(form.front.currentData(), self.fp)
        form.front.setCurrentIndex(2)
        form.name.setText("QA")
        form.server.setText("home.example.invalid")
        form.ip.setText("1.1.1.1")
        form.submit()
        self.assertEqual(form.result(), QDialog.Accepted)
        self.assertEqual(form.result_data["front"], fingerprint(self.state["subscriptions"][1]["nodes"][1]))
        self.assertEqual(self.state, before)

    def test_automatic_preset_selects_subscription_only_for_first_account(self):
        set_pending_front(self.state, self.sid, "")
        form = self.form()
        self.assertEqual((form.sub.currentData(), form.front.currentData()), (self.sid, ""))
        form.reject()
        self.state["accounts"].append({"id": "d" * 32})
        self.assertEqual(self.form().sub.currentData(), "a" * 32)

    def test_local_visibility_keeps_selection_ip_and_account_data(self):
        account = make_account("QA", self.sid, "", "", 0, "", "", "1.1.1.1",
                               self.fp, route="subscription")
        account["target"] = "gpt_app" if sys.platform == "darwin" else "desktop"
        self.state.pop("pending_front")
        self.state.update(accounts=[account], selected=account["id"])
        before = deepcopy(self.state)
        form = self.form(account)
        self.assertEqual(form.front.currentText(), "节点 01")
        QTest.mouseClick(form.front_eye, Qt.LeftButton)
        self.assertEqual(form.front.currentText(), "alias-b")
        self.assertNotIn("secret", form.front.itemText(2))
        self.assertEqual(form.front_eye.accessibleName(), "隐藏节点名称")
        QTest.keyClick(form.front_eye, Qt.Key_Space)
        self.assertEqual(form.front.currentText(), "节点 01")
        self.assertEqual(form.front_eye.accessibleName(), "显示节点名称")
        form.front_eye.click()
        form.submit()
        self.assertEqual(form.result_data, account)
        self.assertEqual(self.state, before)
        self.assertEqual(self.form(account).front.currentText(), "节点 01")

    def test_alias_survives_masking_new_account_and_reopening_existing_account(self):
        nodes = self.state["subscriptions"][1]["nodes"]
        alias = "🇸🇬 SG @Premium " + "a" * 80 + " | 01"
        nodes.append(dict(nodes[0], name=alias))
        set_pending_front(self.state, self.sid, self.fp, alias)
        form = self.form()
        self.assertEqual(form.front.count(), 4)
        self.assertEqual(form.front.currentText(), "节点 03")
        self.assertIsNone(form.front.itemData(1, Qt.ToolTipRole))
        form.front_eye.click()
        self.assertEqual(form.front.count(), 4)
        self.assertEqual(form.front.currentText(), alias)
        form.front_eye.click()
        form.name.setText("QA")
        form.server.setText("home.example.invalid")
        form.ip.setText("1.1.1.1")
        form.submit()
        self.assertEqual(form.result_data["front_alias"], alias)
        self.state.pop("pending_front")
        account = dict(form.result_data, route="subscription", residential=None)
        self.state.update(privacy=False, accounts=[account], selected=account["id"])
        edit = self.form(account)
        self.assertEqual(edit.front.currentText(), alias)
        edit.front.setCurrentIndex(1)
        self.assertEqual(edit.ip.text(), "1.1.1.1")
        edit.submit()
        self.assertEqual(edit.result_data["front_alias"], nodes[0]["name"])
        self.assertEqual(edit.result_data["front"], self.fp)
