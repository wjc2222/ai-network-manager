"""Card -> persisted selection -> session input, with synthetic, offline accounts."""
import unittest
from copy import deepcopy
from unittest.mock import patch
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget, QDialog
from claude_net import engine
from claude_net.dialogs import AccountForm
from claude_net.model import candidates, fingerprint, replace_subscription
from claude_net.proxy_pages import select_node, selection_scope
from test_account_cards import example_state, open_window, settle, close_window


def fixture():
    state = example_state()
    first = state["subscriptions"][0]
    first.update(nodes=[
        dict(name="东京 01", type="http", server="one.example.org", port=443, tls=True),
        dict(name="日本别名", type="http", server="one.example.org", port=443, tls=True),
        dict(name="伦敦 02", type="trojan", server="two.example.org", port=443, password="dummy")
    ], skipped={"暂不支持 ECH": 30})
    state["subscriptions"].append(dict(first, id="b"*32, source="url", value="https://sub.example.org/x?secret",
                                        nodes=[dict(first["nodes"][0], name="新加坡", server="other.example.org")]))
    return state


class SubscriptionBoardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def start(self, state=None):
        self.w = open_window(state or fixture())
        self.addCleanup(close_window, self.w)
        self.w._clash_snapshot = ("", "", "")
        self.w.goto(6)
        settle()
        return self.w

    def item(self, name):
        value = self.w.scroll.widget().findChild(QWidget, name)
        self.assertTrue(value and value.isVisible(), name)
        return value

    def tap(self, name):
        QTest.mouseClick(self.item(name), Qt.LeftButton)
        settle()

    def test_click_is_a_real_account_pin_then_automatic_restores_candidates(self):
        w = self.start()
        before = deepcopy(w.state)
        self.assertEqual(len(self.item("nodeGrid").items), 4)
        self.assertNotIn("东京", self.item("nodeCard_0").accessibleName())
        self.assertNotIn("secret", self.item("subscriptionCard_1").toolTip())
        self.tap("toggleNodeNames")
        self.assertIn("东京", self.item("nodeCard_0").accessibleName())
        self.assertNotIn("secret", self.item("subscriptionCard_1").toolTip())
        self.item("nodeSearch").setText("日本别名")
        settle()
        self.assertEqual(len(self.item("nodeGrid").items), 1)
        self.assertIn("日本别名", self.item("nodeCard_1").accessibleName())
        self.item("nodeSearch").clear()
        self.item("nodeProtocol").setCurrentIndex(self.item("nodeProtocol").findData("Trojan"))
        settle()
        self.assertEqual(len(self.item("nodeGrid").items), 1)
        QTest.keyClick(self.item("nodeCard_2"), Qt.Key_Return)
        settle()
        self.assertTrue(self.item("nodeCard_2").isChecked())
        sub = before["subscriptions"][0]
        account = w.store.state["accounts"][0]
        self.assertEqual(w.store.state["accounts"][1:], before["accounts"][1:])
        self.assertEqual(account["residential"], before["accounts"][0]["residential"])
        self.assertEqual(account["expected"], before["accounts"][0]["expected"])
        self.assertEqual(candidates(account, sub), [sub["nodes"][2]])
        with patch.object(w, "usable_profile", return_value=True), patch("claude_net.window.Session") as session:
            w.start("probe_once")
            saved, subscription, mode = session.return_value.start.call_args.args
            self.assertEqual(candidates(saved, subscription), [sub["nodes"][2]])
            self.assertEqual(mode, "probe_once")
            session.return_value.active = False
            w.route_token = None
            w.clear_evidence()
        w.goto(7)
        w.goto(6)
        settle()
        self.assertNotIn("伦敦", self.item("nodeCard_2").accessibleName())
        self.tap("nodeAuto")
        self.assertEqual(w.selected()["front"], "")
        self.assertEqual(len(candidates(w.selected(), sub)), 2)

    def test_original_names_and_duplicate_alias_survive_reopen(self):
        state = fixture()
        state.pop("privacy")
        name = "🇯🇵东京-A2_Gemini@Pro " + "高速" * 41
        sub = state["subscriptions"][0]
        sub["nodes"][1]["name"] = name
        w = self.start(state)
        self.assertEqual(self.item("nodeCard_1").accessibleName(), name)
        self.tap("nodeCard_1")
        self.assertEqual(w.selected()["front_alias"], name)
        self.assertEqual(candidates(w.selected(), sub), [sub["nodes"][1]])
        self.assertNotIn("8.8.8.8", w.ip_text("8.8.8.8"))
        self.start(w.store.load())
        self.assertTrue(self.item("nodeCard_1").isChecked())
        self.assertFalse(self.item("nodeCard_0").isChecked())
        self.tap("nodeCard_0")
        self.assertTrue(self.item("nodeCard_0").isChecked())
        self.assertEqual(candidates(self.w.selected(), sub), [sub["nodes"][0]])
        self.tap("nodeAuto")
        self.assertNotIn("front_alias", self.w.selected())

    def test_masked_route_numbers_match_form_and_mask_survives_refresh(self):
        state = fixture()
        state.pop("privacy")
        w = self.start(state)
        self.tap("toggleNodeNames")
        self.assertEqual("节点 02", self.item("nodeCard_1").accessibleName())
        self.assertEqual(self.item("nodeCard_2").accessibleName(), "节点 03")
        self.tap("nodeCard_2")
        d = AccountForm(w, w.state, w.selected())
        self.assertEqual(d.front.currentText(), "节点 03")
        self.assertEqual(d.front.currentData(), w.selected()["front"])
        d.close()
        sub = w.state["subscriptions"][0]
        with (patch("claude_net.window.load_nodes", return_value=(sub["nodes"], {})),
              patch.object(w, "task", side_effect=lambda work, done: done(work()))):
            w.import_task(sub["name"], sub["source"], sub["value"], sub["id"])
        w.draw()
        settle()
        self.assertEqual(self.item("nodeCard_2").accessibleName(), "节点 03")
        self.assertNotIn("sub.example.org", self.item("subscriptionCard_1").toolTip())

    def test_first_account_cannot_save_front_as_its_own_landing(self):
        w = self.start(dict(fixture(), accounts=[], selected=""))
        self.tap("nodeCard_0")
        d = AccountForm(w, w.state)
        d.name.setText("测试")
        d.server.setText("one.example.org")
        d.ip.setText("8.8.8.8")
        d.submit()
        self.assertIn("循环", d.error.text())
        self.assertFalse(hasattr(d, "result_data"))
        self.assertIn("pending_front", w.store.load())
        d.close()

    def test_browsing_requires_explicit_confirmation_before_rebinding(self):
        w = self.start()
        state = deepcopy(w.state)
        self.tap("subscriptionCard_1")
        self.assertEqual(w.state, state)
        with patch.object(w, "ask", return_value=False) as ask:
            self.tap("nodeCard_0")
            ask.assert_called_once()
        self.assertEqual(w.state, state)
        self.assertFalse(self.item("nodeCard_0").isChecked())
        with patch.object(w, "ask", return_value=True):
            self.tap("nodeCard_0")
        self.assertEqual(w.selected()["sub"], state["subscriptions"][1]["id"])
        self.assertEqual(w.selected()["expected"], state["accounts"][0]["expected"])
        self.assertEqual(w.selected()["front"], fingerprint(state["subscriptions"][1]["nodes"][0]))

    def test_no_account_pending_form_consumption_and_removal(self):
        state = dict(fixture(), accounts=[], selected="")
        w = self.start(state)
        self.tap("subscriptionCard_1")
        self.tap("nodeCard_0")
        sub = state["subscriptions"][1]
        fp = fingerprint(sub["nodes"][0])
        self.assertEqual(w.store.state["pending_front"], {"sub": sub["id"], "front": fp})
        d = AccountForm(w, w.store.load())
        self.assertEqual(d.front.currentData(), fp)
        d.name.setText("工作")
        d.server.setText("home.example.org")
        d.ip.setText("8.8.8.8")
        d.submit()
        d.imported_subscriptions, d.launch_after = [], False
        with patch("claude_net.window.SetupWizard", return_value=d), \
             patch.object(d, "exec", return_value=QDialog.Accepted), \
             patch.object(w, "usable_profile", return_value=True):
            w.account_form()
        self.assertNotIn("pending_front", w.store.state)
        self.assertEqual(w.selected()["front"], fp)
        self.assertEqual(w.selected()["sub"], sub["id"])
        self.assertEqual(w.selected()["route"], "chain")
        other = self.start(state)
        self.tap("nodeCard_0")
        with patch.object(other, "ask", return_value=True):
            other.remove_sub(other.state["subscriptions"][0])
        self.assertNotIn("pending_front", other.store.state)
        self.assertEqual(len(other.store.state["subscriptions"]), 1)

    def test_busy_or_save_failure_no_change_and_test_button_does_not_pin(self):
        w = self.start()
        before = deepcopy(w.state)
        with patch.object(w, "_measure_proxy") as measure:
            self.tap("nodeCard_2_test")
            measure.assert_called_once_with(before["selected"], before["subscriptions"][0]["id"],
                                            fingerprint(before["subscriptions"][0]["nodes"][2]))
        self.assertEqual(w.state, before)
        with patch.object(w.store, "save", side_effect=OSError), patch.object(w, "warn") as warn:
            self.tap("nodeCard_1")
            warn.assert_called_once()
        self.assertFalse(self.item("nodeCard_1").isChecked())
        self.assertEqual(w.state, before)
        w.route_token = object()
        w.draw()
        settle()
        self.assertFalse(self.item("nodeCard_1").isEnabled())
        self.assertFalse(self.item("nodeCard_1_test").isEnabled())
        w.route_token = None

    def test_many_nodes_and_minimum_size(self):
        state = fixture()
        state["subscriptions"][0]["nodes"] = [
            dict(name="超长节点名称" * 20 + str(i), type="http", server=f"n{i}.example.org", port=443)
            for i in range(134)]
        w = self.start(state)
        w.resize(890, 650)
        settle()
        self.assertEqual(self.item("nodeGrid").columns, 2)
        self.assertEqual(w.scroll.horizontalScrollBar().maximum(), 0)
        self.assertEqual(len(self.item("nodeGrid").items), 121)
        self.item("nodeSearch").setText("134")
        settle()
        self.tap("nodeCard_133")
        self.assertEqual(w.selected()["front"], fingerprint(state["subscriptions"][0]["nodes"][-1]))
        self.item("nodeSearch").setText("no match")
        settle()
        self.assertEqual(self.w.scroll.widget().findChild(QWidget, "nodeGrid").items, [])


class SelectionRules(unittest.TestCase):
    def test_refresh_inserting_an_alias_keeps_original_name(self):
        state = fixture()
        sub = state["subscriptions"][0]
        original = sub["nodes"][2]
        select_node(state, selection_scope(state), sub["id"], fingerprint(original))
        replace_subscription(state, sub["id"], [dict(original, name="新别名"), *sub["nodes"]])
        self.assertEqual(candidates(state["accounts"][0], sub), [original])

    def test_confirmed_chain_upgrade_and_subscription_only_exit(self):
        for selected in (1, 2):
            state = fixture()
            a = state["accounts"][selected]
            state["selected"] = a["id"]
            sid = state["subscriptions"][0]["id"]
            node = state["subscriptions"][0]["nodes"][2]
            if selected == 2:
                with self.assertRaises(ValueError):
                    select_node(state, selection_scope(state), sid, fingerprint(node))
                self.assertEqual(a["route"], "residential")
            a.update(route_samples=[{}], exit_check={}, last="old")
            expected = a["expected"]
            select_node(state, selection_scope(state), sid, fingerprint(node), rebind=selected == 2)
            self.assertEqual(a["expected"], expected)
            self.assertNotIn("exit_check", a)
            self.assertNotIn("route_samples", a)
            self.assertEqual(a["last"], "")
            cfg = engine._config(node, a["residential"], 0, route=a["route"])
            if selected == 1:
                self.assertEqual(a["route"], "subscription")
                self.assertIsNone(a["residential"])
                self.assertEqual(cfg["rules"][-1], "MATCH,Subscription")
            else:
                self.assertEqual(a["route"], "chain")
                self.assertEqual(cfg["proxies"][1]["dialer-proxy"], cfg["proxies"][0]["name"])
                self.assertEqual(cfg["rules"][-1], "MATCH,Residential")

    def test_stale_selection_and_loop_fail_before_mutation(self):
        state = fixture()
        sub = state["subscriptions"][0]
        scope = selection_scope(state)
        fp = fingerprint(sub["nodes"][0])
        state["selected"] = state["accounts"][1]["id"]
        with self.assertRaises(ValueError):
            select_node(state, scope, sub["id"], fp)
        state["selected"] = state["accounts"][0]["id"]
        n = sub["nodes"][0]
        state["accounts"][0]["residential"].update(server=n["server"], port=n["port"])
        before = deepcopy(state)
        with self.assertRaises(ValueError):
            select_node(state, selection_scope(state), sub["id"], fp)
        self.assertEqual(before, state)
        selected = fingerprint(sub["nodes"][2])
        select_node(state, selection_scope(state), sub["id"], selected)
        with self.assertRaises(ValueError):
            replace_subscription(state, sub["id"], sub["nodes"][:2])
        self.assertEqual(len(sub["nodes"]), 3)
