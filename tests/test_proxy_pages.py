"""No live subscriber data or network is required for these checks."""
import copy
import os
import threading
import unittest
from unittest.mock import Mock, patch

import yaml

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import (QApplication, QComboBox, QLabel, QLineEdit,
                               QPushButton, QTableWidget, QVBoxLayout, QWidget)

from claude_net import engine, proxy_pages as pages
from claude_net.model import fingerprint
from claude_net.theme import CSS, label


def sample():
    sub = {"id": "s", "name": "测试订阅", "value": "https://s.example.org/?token=hidden",
           "nodes": [{"name": "Alpha", "server": "first.example.org", "port": 443, "type": "http",
                      "username": "private-user", "password": "private-pwd", "tls": True},
                     {"name": "Beta", "server": "second.example.org", "port": 1080, "type": "socks5"}]}
    a = {"id": "owner", "name": "账号甲", "sub": "s", "front": "", "expected": "8.8.8.8",
         "residential": {"type": "http", "server": "home.example.org", "port": 8443,
                         "password": "hidden-home", "username": "hidden-id", "tls": True},
         "blocked": ["block.example.org"]}
    b = dict(a, name="账号乙", id="other")
    return {"selected": a["id"], "accounts": [a, b], "subscriptions": [sub], "privacy": True}


class Logic(unittest.TestCase):
    def test_bind_checks_account_ownership_and_staleness(self):
        d = sample()
        a, b = d["accounts"]
        fp = fingerprint(d["subscriptions"][0]["nodes"][1])
        for args in (("other", "s", fp), ("owner", "stale", fp), ("owner", "s", "gone")):
            with self.assertRaises(ValueError):
                pages.bind_front(d, *args)
        pages.bind_front(d, "owner", "s", fp)
        self.assertEqual(a["front"], fp)
        self.assertEqual(b["front"], "")
        pages.bind_front(d, "owner", "s", "")
        self.assertEqual(a["front"], "")

    def test_config_preview_only_exposes_policy(self):
        d = sample()
        a, sub = d["accounts"][0], d["subscriptions"][0]
        before = copy.deepcopy(d)
        text = pages.config_preview(a, sub, 54321)
        for secret in ("hidden", "Alpha", "Beta", "8.8.8.8", "example.org", "private-user",
                       "private-pwd", "password", "8443", "token=", "secret", "Controller"):
            self.assertNotIn(secret, text)
        self.assertIn("54321", text)
        self.assertIn("NETWORK,UDP,REJECT", text)
        self.assertIn("MATCH,Residential", text)
        self.assertIn("家宽 DoH", text)
        self.assertEqual(d, before)

    def test_explicit_and_legacy_chain_use_the_same_dispatch_and_preview(self):
        d = sample()
        a, sub = d["accounts"][0], d["subscriptions"][0]
        explicit = dict(a, route="chain")
        self.assertEqual(pages._context(a), pages._context(explicit))
        legacy = pages.config_preview(a, sub)
        with patch.object(engine, "_config", wraps=engine._config) as make:
            self.assertEqual(pages.config_preview(explicit, sub), legacy)
            make.assert_called_once_with(sub["nodes"][0], a["residential"], 0, blocked=a["blocked"])
        with patch.object(engine, "find_core", return_value="test"), patch.object(engine, "Engine") as make:
            make.return_value.verify.return_value = {"ip": a["expected"], "ok": True, "probes": ["a", "b"]}
            self.assertEqual(pages.measure_route(explicit, sub["nodes"][0], threading.Event())[0], "双点一致")
            make.assert_called_once_with("test", sub["nodes"][0], a["residential"], a["expected"],
                                         blocked=a["blocked"])

    def test_stale_subscription_action_cannot_pin_a_node_for_residential_only(self):
        d = sample()
        fp = fingerprint(d["subscriptions"][0]["nodes"][0])
        a = d["accounts"][0]
        a.update(route="residential", sub="", front="", last="")
        with self.assertRaises(ValueError):
            pages.bind_front(d, a["id"], "s", fp)
        self.assertEqual((a["sub"], a["front"], a["last"]), ("", "", ""))

    def test_measure_has_exact_account_policy_two_probes_then_stop(self):
        d = sample()
        a = d["accounts"][0]
        n = d["subscriptions"][0]["nodes"][1]
        with patch.object(engine, "find_core", return_value="synthetic"), patch.object(engine, "Engine") as make:
            core = make.return_value
            core.verify.return_value = {"ip": a["expected"], "probes": ["one", "two"], "ok": True}
            with patch.object(pages.time, "perf_counter", side_effect=[1, 1.347]):
                self.assertEqual(pages.measure_route(a, n, threading.Event()), ("双点一致", 347))
            make.assert_called_once_with("synthetic", n, a["residential"], a["expected"], blocked=a["blocked"])
            self.assertEqual([c[0] for c in core.method_calls], ["start", "verify", "stop"])

    def test_single_hop_previews_expose_only_the_selected_protocol_and_route(self):
        for route, exit_name, path, resolver in (
                ("subscription", "Subscription", ["应用", "订阅节点"], "订阅节点 DoH"),
                ("residential", "Residential", ["应用", "家宽出口"], "家宽 DoH")):
            with self.subTest(route=route):
                d = sample()
                a, sub = d["accounts"][0], d["subscriptions"][0]
                if route == "subscription":
                    a.update(route=route, expected="", residential=None)
                    node = sub["nodes"][0]
                else:
                    a.update(route=route, sub="", front="", last="")
                    sub = node = None
                before = copy.deepcopy(d)
                with patch.object(engine, "_config", wraps=engine._config) as make:
                    text = pages.config_preview(a, sub)
                    make.assert_called_once_with(node, a["residential"], 0, blocked=a["blocked"], route=route)
                preview = yaml.safe_load(text)
                self.assertEqual(preview["连接顺序"], path)
                self.assertEqual(preview["基础规则"][-1], "MATCH," + exit_name)
                self.assertEqual(preview["DNS"]["常规查询"], resolver)
                self.assertEqual(preview["节点协议" if route == "subscription" else "家宽协议"], "HTTPS")
                if route == "subscription":
                    self.assertNotIn("家宽", text)
                for secret in ("前置", "hidden", "Alpha", "8.8.8.8", "example.org", "private-",
                               "password", "8443", "token=", "secret", "Controller"):
                    self.assertNotIn(secret, text)
                self.assertEqual(d, before)

    def test_subscription_can_verify_an_unpinned_ipv4_but_not_invalid_or_weak_proof(self):
        d = sample()
        a, node = d["accounts"][0], d["subscriptions"][0]["nodes"][0]
        a.update(route="subscription", expected="", residential=None)
        for ip, probes, result in (("1.1.1.1", ["a", "b"], True), ("1.1.1.1", ["a", "a"], False),
                                   ("127.0.0.1", ["a", "b"], False), ("", ["a", "b"], False),
                                   ("::1", ["a", "b"], False), (None, ["a", "b"], False)):
            with self.subTest(ip=ip, probes=probes), patch.object(engine, "find_core", return_value="test"), \
                    patch.object(engine, "Engine") as make:
                make.return_value.verify.return_value = {"ip": ip, "probes": probes, "ok": True}
                status, duration = pages.measure_route(a, node, threading.Event())
                make.assert_called_once_with("test", node, None, "", blocked=a["blocked"], route="subscription")
                self.assertEqual(status == "双点一致", result)
                self.assertEqual(duration is not None, result)
                make.return_value.stop.assert_called_once()

    def test_single_hop_still_requires_a_configured_ip_to_match_and_closes_the_core(self):
        for route in ("residential", "subscription"):
            with self.subTest(route=route), patch.object(engine, "find_core", return_value="test"), \
                    patch.object(engine, "Engine") as make:
                d = sample()
                a = d["accounts"][0]
                a["route"] = route
                if route == "residential":
                    a.update(sub="", front="", last="")
                    node = None
                else:
                    a["residential"] = None
                    node = d["subscriptions"][0]["nodes"][0]
                make.return_value.verify.return_value = {"ip": "1.1.1.1", "probes": ["a", "b"], "ok": True}
                self.assertEqual(pages.measure_route(a, node, threading.Event()), ("出口未核实", None))
                make.assert_called_once_with("test", node, a["residential"], a["expected"],
                                             blocked=a["blocked"], route=route)
                make.return_value.stop.assert_called_once()

    def test_reject_weak_proof_and_stop_after_failures(self):
        d = sample()
        a, n = d["accounts"][0], d["subscriptions"][0]["nodes"][0]
        for value in ({"ip": "8.8.8.8", "probes": ["a", "a"], "ok": True},
                      {"ip": "1.1.1.1", "probes": ["a", "b"], "ok": True},
                      engine.EngineError("sensitive"), "startup-error"):
            with patch.object(engine, "find_core"), patch.object(engine, "Engine") as make:
                core = make.return_value
                if value == "startup-error":
                    core.start.side_effect = RuntimeError("sensitive")
                elif isinstance(value, Exception):
                    core.verify.side_effect = value
                else:
                    core.verify.return_value = value
                text, duration = pages.measure_route(a, n, threading.Event())
                self.assertIsNone(duration)
                self.assertNotIn("sensitive", text)
                core.stop.assert_called_once()

    def test_cancel_before_start(self):
        e = threading.Event()
        e.set()
        with patch.object(engine, "find_core") as find:
            self.assertEqual(pages.measure_route({}, {}, e), ("已取消", None))
            find.assert_not_called()


class Harness(pages.ProxyPages, QWidget):
    def __init__(self):
        super().__init__()
        self.state = sample()
        self.port = 0
        self.mode = "idle"
        self.busy = False
        self.session = Mock(active=False)
        self.setStyleSheet(CSS)
        self.layout = QVBoxLayout(self)
        self.account_form = Mock()
        self.check_exit = Mock()
        self.log = Mock()
        self.draw = Mock()
        self.clear_evidence = Mock()
        self.warn = Mock()

    def selected(self):
        return self.state["accounts"][0]

    def ip_text(self, s):
        return "••••" if self.state["privacy"] else s

    def heading(self, text, action):
        self.layout.addWidget(action)

    def stopped(self):
        return not self.session.active and not self.busy

    def save(self, apply):
        apply(self.state)
        return True

    def subscriptions(self):
        self.layout.addWidget(label("Clash 配置"))


class PageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.w = Harness()

    def tearDown(self):
        self.w.close()
        self.w.deleteLater()
        self.app.processEvents()

    def button(self, text):
        return next(b for b in self.w.findChildren(QPushButton) if b.text() == text)

    def test_aliases_show_one_active_route(self):
        w = self.w
        nodes = w.state["subscriptions"][0]["nodes"]
        nodes.insert(1, dict(nodes[0], name="Alias"))
        w.selected()["last"] = fingerprint(nodes[0])
        w.mode = "up"
        w.proxies()
        table = w.findChild(QTableWidget, "proxyNodes")
        self.assertEqual([table.item(r, 2).text() for r in range(table.rowCount())], ["使用中", "候选"])
        self.assertEqual(pages.candidates(w.selected(), w.state["subscriptions"][0])[0]["name"], "Alpha")

    def test_mask_filter_and_bind_selected_row(self):
        w = self.w
        w.proxies()
        table = w.findChild(QTableWidget, "proxyNodes")
        self.assertEqual(table.rowCount(), 2)
        self.assertEqual(table.item(0, 0).text(), "节点 01")
        self.assertFalse(any("8.8.8.8" in x.text() for x in w.findChildren(QLabel)))
        w.findChild(QLineEdit, "proxySearch").setText("02")
        self.assertEqual(table.rowCount(), 1)
        self.assertEqual(table.item(0, 1).text(), "SOCKS5")
        self.button("固定前置").click()
        self.assertEqual(w.selected()["front"], fingerprint(w.state["subscriptions"][0]["nodes"][1]))

    def test_clear_empty_filter_restore_search_and_rebind(self):
        w = self.w
        w.state["privacy"] = False
        w.proxies()
        table = w.findChild(QTableWidget, "proxyNodes")
        filt = w.findChild(QComboBox, "proxyProtocol")
        q = w.findChild(QLineEdit, "proxySearch")
        filt.setCurrentIndex(filt.findData("HTTPS"))
        self.assertEqual(table.rowCount(), 1)
        q.setText("bEta")
        self.assertEqual(table.rowCount(), 0)
        self.assertFalse(self.button("固定前置").isEnabled())
        filt.setCurrentIndex(0)
        self.assertEqual(table.item(0, 0).text(), "Beta")
        self.button("更换家宽或订阅").click()
        w.account_form.assert_called_once_with(existing=w.selected())

    def test_no_edits_while_active(self):
        w = self.w
        w.session.active = True
        w.proxies()
        for name in ("固定前置", "恢复自动", "测试整条线路", "更换家宽或订阅"):
            self.assertFalse(self.button(name).isEnabled())
        w._bind_proxy("owner", "s", fingerprint(w.state["subscriptions"][0]["nodes"][0]))
        self.assertEqual(w.selected()["front"], "")

    def test_residential_has_exit_and_edit_actions_without_any_subscription(self):
        w = self.w
        w.selected().update(route="residential", sub="", front="", last="")
        w.state["subscriptions"] = []
        w._show_config = Mock()
        w.proxies()
        self.assertIsNone(w.findChild(QTableWidget, "proxyNodes"))
        text = " ".join(x.text() for x in w.findChildren(QLabel))
        self.assertIn("仅家宽", text)
        self.assertNotIn("8.8.8.8", text)
        self.assertNotIn("前置", text)
        self.button("编辑家宽").click()
        self.button("检查出口 IP").click()
        self.button("预览与导出").click()
        w.account_form.assert_called_once_with(existing=w.selected())
        w.check_exit.assert_called_once()
        w._show_config.assert_called_once()

    def test_connected_residential_can_recheck_exit_but_cannot_edit(self):
        w = self.w
        w.selected().update(route="residential", sub="", front="", last="")
        w.state["subscriptions"] = []
        w.mode, w.session.active = "up", True
        w.proxies()
        self.assertFalse(self.button("编辑家宽").isEnabled())
        self.button("检查出口 IP").click()
        w.check_exit.assert_called_once()

    def test_subscription_displays_node_actions_and_no_residential_or_fixed_ip_claim(self):
        w = self.w
        w.selected().update(route="subscription", expected="", residential=None)
        w._measure_proxy = Mock()
        w.proxies()
        text = " ".join(x.text() for cls in (QLabel, QPushButton) for x in w.findChildren(cls))
        self.assertIn("订阅节点", text)
        for term in ("前置", "家宽", "预期出口", "固定 IP"):
            self.assertNotIn(term, text)
        fp = fingerprint(w.state["subscriptions"][0]["nodes"][0])
        self.button("测试节点").click()
        w._measure_proxy.assert_called_once_with("owner", "s", fp)
        self.button("固定节点").click()
        self.assertEqual(w.selected()["front"], fp)
        self.assertNotIn("前置", str(w.log.call_args))

    def test_task_cancel_and_cleanup_are_idempotent(self):
        w = self.w
        fp = fingerprint(w.state["subscriptions"][0]["nodes"][1])
        tasks = []
        w.task = lambda fn, done: tasks.append((fn, done))
        w._measure_proxy("owner", "s", fp)
        self.assertTrue(w.proxy_testing)
        self.assertTrue(w.cancel_proxy_test())
        fn, done = tasks.pop()
        done(fn())
        self.assertFalse(w.proxy_testing)
        self.assertFalse(w.cancel_proxy_test())
        self.assertNotIn("private", str(w.log.call_args))
        self.assertEqual(w.selected()["front"], "")

    def test_clash_page_has_actual_managed_port_and_no_host_edit(self):
        w = self.w
        w.mode, w.port = "up", 54321
        with patch.object(pages, "clash_status", return_value=("运行中", "已安装", "系统端口")):
            w.clash_config()
        text = " ".join(x.text() for x in w.findChildren(QLabel))
        self.assertIn("54321", text)
        self.assertIn("规则模式", text)
        self.assertNotIn("8.8.8.8", text)


if __name__ == "__main__":
    unittest.main()
