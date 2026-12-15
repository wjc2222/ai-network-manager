"""Offline subscription dialogs and independent Windows core status."""
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from claude_net import engine, proxy_pages
from claude_net.dialogs import SubForm, RefreshForm
from test_account_cards import close_window, example_state, open_window, settle


URL = "https://provider.example.org/subscribe?token=synthetic"
YAML = b"proxies:\n- {name: updated, type: http, server: node.example.org, port: 443}\n"


class IndependentUi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def start(self, state):
        w = open_window(state)
        self.addCleanup(close_window, w)
        w._clash_snapshot = ("未检测到进程", "内置 Mihomo 1.19.33", "未检测到固定回环代理")
        w.goto(6)
        settle()
        return w

    def test_switching_source_resets_direct_and_keeps_local_imports(self):
        w = self.start(example_state())
        with patch("claude_net.dialogs.verge_profiles", return_value=[("示例", "sample.yaml")]):
            d = SubForm(w)
        d.show()
        settle()
        self.assertFalse(d.direct.isVisible())
        self.assertEqual(d.verge.currentData(), "sample.yaml")
        d.source.setCurrentIndex(1)
        settle()
        self.assertTrue(d.direct.isVisible())
        self.assertIn("系统会解析订阅域名", d.direct.accessibleDescription())
        self.assertIn("本机出口 IP", d.hint.text())
        QTest.keyClick(d.direct, Qt.Key_Space)
        self.assertTrue(d.direct.isChecked())
        d.source.setCurrentIndex(2)
        self.assertFalse(d.direct.isChecked())
        self.assertFalse(d.hint.isVisible())
        d.file.setText("local.yml")
        d.submit()
        self.assertEqual(d.result_data, ("示例", "file", "local.yml"))
        sub = w.state["subscriptions"][0]
        with patch.object(RefreshForm, "exec") as dialog, patch.object(w, "import_task") as update:
            w.refresh_subscription(sub)
            dialog.assert_not_called()
            update.assert_called_once_with(sub["name"], "file", sub["value"], sub["id"], direct=False)

    def test_import_then_refresh_requires_new_consent(self):
        w = self.start({})
        def import_direct(d):
            self.assertEqual(d.source.currentIndex(), 1)
            self.assertFalse(d.direct.isChecked())
            d.name.setText("测试")
            d.url.setText(URL)
            d.direct.click()
            d.submit()
            return d.result()

        def refresh_proxy(d):
            self.assertFalse(d.direct.isChecked())
            d.submit()
            return d.result()

        with (patch("claude_net.dialogs.verge_profiles", return_value=[]),
              patch("claude_net.window.fetch_subscription", return_value=YAML) as fetch,
              patch.object(w, "task", side_effect=lambda work, done: done(work())),
              patch.object(SubForm, "exec", import_direct),
              patch.object(RefreshForm, "exec", refresh_proxy)):
            w.sub_form()
            fetch.assert_called_once_with(URL, metadata={}, direct=True)
            sub = w.store.load()["subscriptions"][0]
            self.assertNotIn("direct", sub)
            fetch.reset_mock()
            w.refresh_subscription(sub)
            fetch.assert_called_once_with(URL, metadata={})

    def test_refresh_cancel_failures_and_direct_retry(self):
        state = example_state()
        state["subscriptions"][0].update(source="url", value=URL)
        w = self.start(state)
        before = w.store.load()
        def refresh(d):
            self.assertFalse(d.direct.isChecked())
            if direct:
                d.direct.click()
            if direct is None:
                d.reject()
            else:
                d.submit()
            return d.result()

        with (patch.object(RefreshForm, "exec", refresh), patch.object(w, "warn") as warn,
              patch("claude_net.window.fetch_subscription",
                    side_effect=[ValueError("代理不可用"), ValueError("下载失败"), YAML]) as fetch):
            for direct, calls in ((None, 0), (False, 1), (True, 2), (True, 3)):
                button = next(b for b in w.scroll.widget().findChildren(QPushButton) if b.text()=="刷新")
                button.click()
                for _ in range(30):
                    settle()
                    if not w.busy:
                        break
                self.assertFalse(w.busy)
                self.assertEqual(fetch.call_count, calls)
                if calls < 3:
                    self.assertEqual(w.store.load(), before)
                if calls:
                    self.assertEqual(fetch.call_args.kwargs.get("direct", False), direct)
            self.assertEqual(warn.call_count, 2)
        sub = w.store.load()["subscriptions"][0]
        self.assertEqual(sub["nodes"][0]["name"], "updated")
        self.assertNotIn("direct", sub)

    def test_config_displays_core_separately_from_optional_client(self):
        w = self.start({})
        texts = [s.text() for s in w.scroll.widget().findChildren(QLabel)]
        self.assertIn("内置 Mihomo 1.19.33", texts)
        self.assertIn("本机代理（可选）", texts)
        with (patch.object(proxy_pages.psutil, "process_iter", return_value=[]),
              patch.object(proxy_pages.store, "_proxy_address", side_effect=ValueError),
              patch.object(engine, "core_label", side_effect=["外部 Clash Verge 内核", engine.EngineError()])):
            self.assertEqual(proxy_pages.clash_status()[1], "外部 Clash Verge 内核")
            self.assertEqual(proxy_pages.clash_status()[1], "未找到兼容内核")
