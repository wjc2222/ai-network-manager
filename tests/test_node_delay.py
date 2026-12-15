"""Offline checks for per-subscription measurements and catalog display."""
from copy import deepcopy
import threading
import unittest
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication, QWidget

from claude_net import node_delay
from claude_net.model import fingerprint
from claude_net.proxy_pages import PendingCore
from test_account_cards import close_window, open_window, settle
from test_subscription_view import fixture


class DelayProbeTests(unittest.TestCase):
    def test_tunnel_only_tls_204_and_live_owner_required(self):
        core = Mock(port=42117)
        event = threading.Event()
        with (patch.object(node_delay.http.client, "HTTPSConnection") as https,
              patch.object(node_delay.ssl, "SSLContext") as tls,
              patch.object(node_delay.time, "perf_counter", side_effect=[10, 10.123])):
            conn = https.return_value
            response = conn.getresponse.return_value.__enter__.return_value
            response.status = 204
            self.assertEqual(node_delay._https_delay(core, event), 123)
            tls.assert_called_once_with(node_delay.ssl.PROTOCOL_TLS_CLIENT)
            tls.return_value.load_default_certs.assert_called_once()
            https.assert_called_once_with("127.0.0.1", 42117, timeout=5, context=tls.return_value)
            self.assertEqual(conn.auto_open, 0)
            conn.set_tunnel.assert_called_once_with("www.gstatic.com", 443)
            self.assertEqual(conn.request.call_args.args, ("GET", "/generate_204"))
            self.assertEqual(conn.request.call_args.kwargs["headers"]["Host"], "www.gstatic.com")
            conn.close.assert_called_once()
        for status, alive in ((200, True), (302, True), (204, False)):
            with (self.subTest(status=status, alive=alive),
                  patch.object(node_delay.http.client, "HTTPSConnection") as https,
                  patch.object(node_delay.ssl, "SSLContext")):
                core.alive.side_effect = [True, True, True, alive]
                conn = https.return_value
                conn.getresponse.return_value.__enter__.return_value.status = status
                self.assertIsNone(node_delay._https_delay(core, event))
                conn.close.assert_called_once()

    def test_isolated_subscription_only_cancel_and_preserve_failed_stop(self):
        node = fixture()["subscriptions"][0]["nodes"][2]
        event = threading.Event()
        with (patch.object(node_delay.engine, "find_core", return_value="fake"),
              patch.object(node_delay.engine.Engine, "_for_delay") as create,
              patch.object(node_delay, "_https_delay", side_effect=OSError("secret")) as probe):
            core = create.return_value
            self.assertIsNone(node_delay.measure_node(node, event))
            create.assert_called_once_with("fake", node)
            core.stop.assert_called_once()
            core.verify.assert_not_called()
            event.set()
            self.assertIsNone(node_delay.measure_node(node, event))
            create.assert_called_once()
            event.clear()
            core.stop.side_effect = OSError("secret")
            with self.assertRaises(PendingCore) as error:
                node_delay.measure_node(node, event)
            self.assertIs(error.exception.core, core)
            self.assertNotIn("secret", str(error.exception))
            self.assertEqual(probe.call_count, 2)

    def test_cancel_interrupts_stalled_connect(self):
        event = threading.Event()
        released = threading.Event()
        with (patch.object(node_delay.http.client, "HTTPSConnection") as https,
              patch.object(node_delay.ssl, "SSLContext")):
            conn = https.return_value
            conn.sock.shutdown.side_effect = lambda _: released.set()
            conn.connect.side_effect = lambda: (event.set(), released.wait(2))
            self.assertIsNone(node_delay._https_delay(Mock(port=41417), event))
            self.assertTrue(released.is_set())
            conn.request.assert_not_called()
            conn.close.assert_called_once()


class DelayBoardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def open_board(self, state):
        self.window = w = open_window(state)
        self.addCleanup(close_window, w)
        w._clash_snapshot = ("", "", "")
        w.resize(890, 650)
        w.goto(6)
        settle()
        return w

    def widget(self, key):
        widget = self.window.scroll.widget().findChild(QWidget, key)
        self.assertIsNotNone(widget, key)
        return widget

    def test_same_names_no_account_all_single_and_subscription(self):
        state = dict(fixture(), accounts=[], selected="", privacy=False)
        base = state["subscriptions"][0]
        state["subscriptions"] = [dict(base, id=code*32, verge_uid=code,
                                       expiry="2029-05-08", used_bytes=1 << 30, total_bytes=10 << 30)
                                  for code in "abcd"]
        w = self.open_board(state)
        before = deepcopy(w.state)
        store_before = deepcopy(w.store.state)
        self.assertEqual(w.scroll.horizontalScrollBar().maximum(), 0)
        self.assertEqual(len({t.title for t in self.widget("subscriptionGrid").items}), 4)
        with (patch.object(w, "task", side_effect=lambda fn, done: done(fn())),
              patch.object(node_delay, "measure_node", side_effect=[23, None, 64, 90, 95, 97, 15, 77,
                                                                   98, 57, 61]) as probe):
            self.widget("measureAllSubscriptions").click()
            w.draw()
            settle()
            self.assertEqual(probe.call_count, 8)
            self.assertEqual(self.widget("nodeCard_0_delay").text(), "23 ms")
            self.assertEqual(self.widget("nodeCard_1_delay").text(), "23 ms")
            self.assertEqual(self.widget("nodeCard_2_delay").text(), "失败")
            for tile, ms in zip(self.widget("subscriptionGrid").items, (23, 64, 95, 15)):
                self.assertIn(f"最快 {ms} ms", tile.delay)
                self.assertIn("2029-05-08", tile.due)
                self.assertIn("1 GB / 10 GB", tile.usage)
                self.assertIn(tile.delay, tile.accessibleDescription())
            self.widget("subscriptionCard_1").click()
            settle()
            self.widget("nodeCard_1_delay").click()
            self.assertEqual(probe.call_count, 9)
            self.widget("nodeSearch").setText("伦敦")
            self.widget("measureSubscription").click()
            self.assertEqual(probe.call_count, 11)
        fp = fingerprint(base["nodes"][0])
        self.assertEqual(w._node_delays["a"*32, fp], 23)
        self.assertEqual(w._node_delays["b"*32, fp], 57)
        self.assertEqual(w.state, before)
        self.assertEqual(w.store.state, store_before)

    def test_full_catalog_and_unbound_test_leave_selection_intact(self):
        state = dict(fixture(), privacy=False)
        unavailable = {"name": "原始节点", "type": "custom", "unavailable": "原因"}
        state["subscriptions"][0]["catalog"] = [{"index": 0}, unavailable, {"index": 1}, {"index": 2}]
        w = self.open_board(state)
        before = deepcopy(w.state)
        tile = self.widget("nodeCard_1")
        self.assertEqual(tile.title, "原始节点")
        self.assertIsNone(tile.delay)
        self.assertIsNone(tile.star)
        self.assertIsNone(tile.test)
        self.assertNotIn("原因", tile.toolTip())
        self.assertEqual(self.widget("nodeCard_2").title, "日本别名")
        with patch("claude_net.subscription_view.unavailable_dialog") as dialog:
            tile.click()
            dialog.assert_called_once_with(w, unavailable)
        with (patch.object(w, "task", side_effect=lambda fn, done: done(fn())),
              patch.object(node_delay, "measure_node", return_value=84) as probe):
            self.widget("measureSubscription").click()
            self.assertEqual(probe.call_count, 2)
            self.widget("subscriptionCard_1").click()
            settle()
            self.widget("nodeCard_0_delay").click()
            self.assertEqual(probe.call_count, 3)
            w.mode = "up"
            w.draw()
            settle()
            self.assertFalse(self.widget("nodeCard_0_delay").isEnabled())
            self.assertFalse(self.widget("measureAllSubscriptions").isEnabled())
            node_delay.start_delay(w)
            self.assertEqual(probe.call_count, 3)
            w.mode = "idle"
        self.assertFalse(hasattr(w, "_proxy_times") and w._proxy_times)
        self.assertEqual(w.state, before)

    def test_sixty_one_entries_fit_one_scroll_area_in_source_order(self):
        state = dict(fixture(), privacy=False)
        sub = state["subscriptions"][0]
        sub["nodes"] = [dict(sub["nodes"][0], name=f"节点别名 {i}") for i in range(60)]
        sub["catalog"] = [{"index": i} for i in range(60)]
        sub["catalog"].insert(30, {"name": "原始条目", "type": "custom", "unavailable": "原因"})
        w = self.open_board(state)
        tiles = self.widget("nodeGrid").items
        self.assertEqual(len(tiles), 62)  # Automatic selection plus the entire catalog.
        self.assertEqual(tiles[31].title, "原始条目")
        self.assertEqual(tiles[-1].objectName(), "nodeCard_60")
        self.assertEqual(tiles[-1].title, "节点别名 59")
        w.scroll.ensureWidgetVisible(tiles[-1])
        settle()
        self.assertTrue(tiles[-1].isVisible())
        self.assertEqual(w.scroll.horizontalScrollBar().maximum(), 0)

    def test_worker_shows_partial_result_and_cancels_without_overwriting(self):
        w = self.open_board(fixture())
        started = threading.Event()

        def delayed(node, cancel):
            if node["type"] == "http":
                return 108
            started.set()
            cancel.wait(4)
            return 130

        with patch.object(node_delay, "measure_node", side_effect=delayed) as probe:
            self.widget("measureAllSubscriptions").click()
            self.assertTrue(started.wait(2))
            self.assertTrue(w.busy)
            _, cancel, finished = w._proxy_job
            for _ in range(10):
                settle()
                if self.widget("nodeCard_0_delay").text() == "108 ms":
                    break
            self.assertEqual(self.widget("nodeCard_0_delay").text(), "108 ms")
            self.widget("cancelMeasure").click()
            self.assertTrue(cancel.is_set())
            self.assertTrue(finished.wait(2))
            settle()
            self.assertFalse(w.busy)
            self.assertEqual(list(w._node_delays.values()), [108])
            self.assertEqual(probe.call_count, 2)
            self.assertNotIn("dummy", str(w.logs))

    def test_stale_completions_and_pending_core(self):
        w = self.open_board(fixture())
        jobs = []
        with (patch.object(w, "task", side_effect=lambda fn, done: jobs.append((fn, done))),
              patch.object(node_delay, "measure_node", return_value=28) as probe):
            self.widget("nodeCard_2_delay").click()
            fn, done = jobs.pop()
            values = fn()
            w.state["subscriptions"][0]["nodes"][2]["password"] = "changed"
            done(values)
            self.assertEqual(w._node_delays, {})
            probe.side_effect = PendingCore(Mock())
            node_delay.start_delay(w)
            fn, done = jobs.pop()
            with self.assertRaises(PendingCore):
                fn()
            self.assertFalse(w.proxy_testing)
            self.assertEqual(probe.call_count, 2)

    def test_close_waits_for_failed_cleanup_and_retry(self):
        w = self.open_board(fixture())
        core = Mock()
        with (patch.object(node_delay, "measure_node", side_effect=PendingCore(core)) as probe,
              patch.object(w, "ask") as ask):
            self.widget("measureAllSubscriptions").click()
            self.assertTrue(w._proxy_job[2].wait(3))
            self.assertFalse(w.close())
            ask.assert_not_called()
            settle()
            self.assertIs(w.unclosed_test, core)
            self.assertEqual(w.mode, "stop_failed")
            node_delay.start_delay(w)
            probe.assert_called_once()
            self.assertFalse(w.close())
            w.retry_test_shutdown()
            core.stop.assert_called_once()
            self.assertIsNone(w.unclosed_test)
