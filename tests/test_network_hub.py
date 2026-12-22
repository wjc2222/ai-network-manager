"""Offline checks for route tools. All accounts are synthetic, all stores in memory."""
import os
import sys
import unittest
from copy import deepcopy
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget

from claude_net.model import fingerprint, validate_owners
from claude_net.network_hub import residential_groups, reuse_residential
from claude_net.proxy_pages import PendingCore, selection_scope
from claude_net.subscription_view import change_favorite
from claude_net.webcheck import INLINE_SITES
from test_account_cards import open_window, close_window, settle
from test_subscription_view import fixture


class ResourceTests(unittest.TestCase):
    def test_group_by_complete_endpoint_and_expected_ip(self):
        state = fixture()
        self.assertEqual(len(residential_groups(state)), 1)
        state["accounts"][2]["expected"] = "8.8.8.8"
        self.assertEqual(len(residential_groups(state)), 2)
        state["accounts"][3]["residential"]["password"] = "different"
        self.assertEqual(len(residential_groups(state)), 3)

    def test_reuse_preserves_pin_and_settings_clears_evidence(self):
        state = fixture()
        a = state["accounts"][1]
        state["selected"] = a["id"]
        node = state["subscriptions"][0]["nodes"][1]
        a.update(front=fingerprint(node), front_alias=node["name"], exit_check={},
                 route_samples=[{}], last="stale", blocked=["blocked.invalid"])
        before = deepcopy(state)
        key = next(iter(residential_groups(state)))
        reuse_residential(state, selection_scope(state), key)
        validate_owners(state)
        a = state["accounts"][1]
        self.assertEqual(a["route"], "chain")
        self.assertEqual(a["residential"], state["accounts"][0]["residential"])
        self.assertIsNot(a["residential"], state["accounts"][0]["residential"])
        self.assertEqual(a["expected"], "1.1.1.1")
        for k in ("front", "front_alias", "blocked", "service_times", "target", "sub"):
            self.assertEqual(a[k], before["accounts"][1][k])
        self.assertEqual(a["last"], "")
        self.assertNotIn("route_samples", a)
        self.assertNotIn("exit_check", a)
        self.assertEqual(state["accounts"][0], before["accounts"][0])

    def test_rejects_loop_and_changed_target_before_mutation(self):
        state = fixture()
        a, source = state["accounts"][0], state["accounts"][2]
        node = state["subscriptions"][0]["nodes"][0]
        source["residential"].update(server=node["server"], port=node["port"])
        key = list(residential_groups(state))[1]
        a["front"] = fingerprint(node)
        scope = selection_scope(state)
        before = deepcopy(state)
        with self.assertRaisesRegex(ValueError, "循环"):
            reuse_residential(state, scope, key)
        self.assertEqual(state, before)
        state["selected"] = state["accounts"][1]["id"]
        with self.assertRaises(ValueError):
            reuse_residential(state, scope, key)

    def test_stale_favorite_does_not_write(self):
        state = fixture()
        sub = state["subscriptions"][0]
        with self.assertRaises(ValueError):
            change_favorite(state, sub["id"], "f" * 64)
        self.assertNotIn("favorite_nodes", state)


class HubTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.w = open_window(fixture())
        self.addCleanup(close_window, self.w)
        self.w.resize(890, 650)
        self.w._clash_snapshot = ("示例", "示例", "示例")

    def widget(self, name):
        value = self.w.scroll.widget().findChild(QWidget, name)
        self.assertTrue(value and value.isVisible(), name)
        return value

    def test_tabs_private_resources_and_site_guards(self):
        w = self.w
        w.discreet = True
        w.goto(5)
        for name in ("hubTab_6", "hubTab_11", "hubTab_4", "hubTab_5"):
            self.widget(name).click()
            settle()
            self.assertEqual(w.scroll.horizontalScrollBar().maximum(), 0)
            texts = " ".join(b.text() for b in w.scroll.widget().findChildren(QLabel))
            for secret in ("private.example.invalid", "example-user", "example-pass",
                           "1.1.1.1", "设计工作室", "工作订阅"):
                self.assertNotIn(secret, texts)
        w.goto(2)
        self.widget("hubTab_sites").click()
        settle()
        sites = w.scroll.widget().findChildren(QPushButton, "diagnosticSite")
        if sys.platform == "darwin":
            self.assertFalse(sites)
            copies = [b for b in w.scroll.widget().findChildren(QPushButton) if b.text().startswith("复制 ")]
            self.assertEqual({b.toolTip() for b in copies}, {url for _, url in INLINE_SITES[:6]})
            self.assertTrue(all(b.isVisible() and b.isEnabled() for b in copies))
        else:
            self.assertEqual(len(sites), 6)
            self.assertTrue(all(b.isVisible() and not b.isEnabled() for b in sites))
        self.widget("hubTab_checks").click()
        settle()
        self.widget("sampleTarget")
        self.assertFalse(w.scroll.widget().findChildren(QPushButton, "diagnosticSite"))

    def test_website_buttons_recheck_generation_and_verification(self):
        w = self.w
        with (patch.object(w, "session", Mock(active=True)) as session,
              patch.object(w, "show_inline") as show):
            session.is_verified.return_value = True
            w.mode, w.port, w.exit_generation, w.route_token = "up", 51821, 2, object()
            w.account_id, w.actual = w.state["selected"], "1.1.1.1"
            w.environment_tab = "sites"
            w.goto(2)
            if sys.platform == "darwin":
                # No embedded page on Mac. Every button only copies its public
                # link, including after a route change. Never open a browser.
                copies = [b for b in w.scroll.widget().findChildren(QPushButton)
                          if b.text().startswith("复制 ")]
                self.assertEqual(len(copies), 6)
                with patch.object(QApplication, "clipboard") as clipboard:
                    for button, (_, url) in zip(copies, INLINE_SITES):
                        button.click()
                        clipboard.return_value.setText.assert_called_once_with(url)
                        clipboard.return_value.setText.reset_mock()
                        session.is_verified.return_value = False
                        w.exit_generation += 1
                show.assert_not_called()
                w.mode, w.route_token = "idle", None
                return
            site = self.widget("diagnosticSite")
            site.click()
            show.assert_called_once_with(0)
            session.is_verified.return_value = False
            site.click()
            session.is_verified.return_value = True
            w.exit_generation += 1
            site.click()
            show.assert_called_once()
            w.mode, w.route_token = "idle", None

    def test_favorite_is_fingerprint_only_and_shared_by_aliases(self):
        w = self.w
        w.goto(6)
        settle()
        before = deepcopy(w.state["accounts"])
        self.widget("nodeCard_1_favorite").click()
        settle()
        fp = fingerprint(w.state["subscriptions"][0]["nodes"][0])
        self.assertEqual(w.store.state["favorite_nodes"], [fp])
        self.assertEqual(w.store.state["accounts"], before)
        self.widget("favoriteFilter").click()
        settle()
        self.assertEqual(len(self.widget("nodeGrid").items), 2)
        self.widget("nodeCard_0_favorite").click()
        settle()
        self.assertEqual(w.store.state["favorite_nodes"], [])

    def test_batch_deduplicates_checks_binding_and_does_not_select(self):
        w = self.w
        w.goto(6)
        settle()
        before = deepcopy(w.state)
        jobs = []
        with (patch.object(w, "task", side_effect=lambda fn, done: jobs.append((fn, done))),
              patch.object(w, "ask", return_value=True),
              patch("claude_net.proxy_pages.measure_route", return_value=("双点一致", 17)) as measure):
            self.widget("batchMeasure").click()
            fn, done = jobs.pop()
            done(fn())
            self.assertEqual(measure.call_count, 2)
            self.assertEqual(len(w._proxy_times), 2)
            self.assertEqual(w.state, before)
            self.widget("subscriptionCard_1").click()
            settle()
            self.assertFalse(self.widget("batchMeasure").isEnabled())
            other = w.state["subscriptions"][1]
            w.measure_batch(selection_scope(w.state), other["id"], [fingerprint(other["nodes"][0])])
            self.assertFalse(jobs)

    def test_batch_cancellation_and_unclosed_core_stop_iteration(self):
        w = self.w
        w.goto(6)
        settle()
        jobs = []
        with (patch.object(w, "task", side_effect=lambda fn, done: jobs.append((fn, done))),
              patch.object(w, "ask", return_value=True),
              patch("claude_net.proxy_pages.measure_route", side_effect=PendingCore(Mock())) as measure):
            self.widget("batchMeasure").click()
            fn, done = jobs.pop()
            self.assertTrue(w.cancel_proxy_test())
            done(fn())
            measure.assert_not_called()
            self.widget("batchMeasure").click()
            fn, done = jobs.pop()
            with self.assertRaises(PendingCore):
                fn()
            self.assertFalse(w.proxy_testing)
            measure.assert_called_once()

    def test_filtered_batch_confirm_and_queued_cancellation(self):
        w = self.w
        w.goto(6)
        settle()
        self.widget("nodeSearch").setText("03")
        jobs = []
        with (patch.object(w, "task", side_effect=lambda fn, done: jobs.append((fn, done))),
              patch.object(w, "ask", side_effect=[False, True, True]),
              patch("claude_net.proxy_pages.measure_route", return_value=("双点一致", 12)) as measure):
            self.widget("batchMeasure").click()
            self.assertFalse(jobs)
            self.widget("batchMeasure").click()
            fn, done = jobs.pop()
            done(fn())
            measure.assert_called_once()
            self.assertEqual(measure.call_args.args[1]["name"], "伦敦 02")
            self.widget("batchMeasure").click()
            fn, done = jobs.pop()
            w.busy = True
            w.draw()
            settle()
            self.widget("cancelMeasure").click()
            done(fn())
            w.busy = False
            measure.assert_called_once()

    def test_reuse_decline_and_confirm(self):
        w = self.w
        w.state["selected"] = w.state["accounts"][1]["id"]
        w.goto(11)
        settle()
        before = deepcopy(w.state)
        reuse = next(b for b in w.scroll.widget().findChildren(QPushButton) if b.text() == "复用到当前账号")
        with patch.object(w, "ask", side_effect=[False, True]):
            reuse.click()
            self.assertEqual(w.state, before)
            reuse.click()
            self.assertEqual(w.selected()["route"], "chain")
            self.assertEqual(w.store.state["accounts"][0], before["accounts"][0])
