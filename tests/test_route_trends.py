"""Offline checks for per-account route timing, event ownership and chart interaction."""
import os
import queue
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from claude_net import engine
from claude_net.model import read_state
from claude_net.route_trends import MiniTrend, TrendPanel, sanitize_samples, summary
from claude_net.session import Session
from test_account_cards import close_window, example_state, open_window, settle


def sample(i, result="passed", ms=120):
    return dict(at=1797125200+i, result=result, latency_ms=ms)


class RouteMeasurements(unittest.TestCase):
    def test_two_requests_average_connect_through_response_and_do_not_time_setup(self):
        core = object.__new__(engine.Engine)
        core._lock = threading.RLock()
        core.alive = lambda: True
        core.port = 15000
        core._expected = "8.8.8.8"
        conn = Mock()
        conn.getresponse.return_value.status = 200
        conn.getresponse.return_value.read.return_value = b"8.8.8.8"
        with patch.object(engine.ssl, "create_default_context"), \
                patch.object(engine.http.client, "HTTPSConnection", return_value=conn), \
                patch.object(engine.time, "perf_counter", side_effect=[1, 1.08, 3, 3.24]):
            proof = core.verify()
        self.assertEqual(proof["latency_ms"], 160)
        self.assertEqual(conn.request.call_count, 2)
        self.assertEqual([c.args[0] for c in conn.set_tunnel.call_args_list], proof["probes"])

    def test_session_preserves_measurements_and_sequences_checks(self):
        events = queue.Queue()
        core = SimpleNamespace(port=15000, alive=lambda: True, start=Mock(), stop=Mock(),
                               verify=Mock(return_value=dict(ip="1.1.1.1", probes=["a", "b"], latency_ms=248)))
        session = Session(lambda event,data: events.put((event,data)), locate=lambda:"fixture",
                          core=lambda *args, **kwargs: core, apps=SimpleNamespace(DesktopError=RuntimeError))
        account = example_state()["accounts"][2]
        try:
            for action, outcome in (("probe_once", "probe_complete"), ("verify", "verified")):
                session.start(account, None, action)
                self.assertEqual(events.get(timeout=3)[0], "try")
                event, data = events.get(timeout=3)
                self.assertEqual((event, data["latency_ms"], data["sample_seq"]), (outcome, 248, 1))
                if action == "probe_once":
                    self.assertEqual(events.get(timeout=3)[0], "ended")
                else:
                    session.request("check")
                    event, data = events.get(timeout=3)
                    self.assertEqual((event, data["latency_ms"], data["sample_seq"]), ("recheck", 248, 2))
        finally:
            session.stop()
            if session.thread:
                session.thread.join(3)
        self.assertFalse(session.active)

    def test_history_is_bounded_and_rejects_bad_fields(self):
        self.assertEqual(sanitize_samples({"at": 123}), [])
        self.assertIsNone(summary([])["rate"])
        data = [sample(i) for i in range(100)]
        data += [None, {}, sample(1, []), sample(1, "interrupted"), dict(sample(1), at=True),
                 dict(sample(100), ip="private", password="private"), sample(101, "lost")]
        clean = sanitize_samples(data)
        self.assertEqual(len(clean), 60)
        self.assertEqual(clean[0], sample(42))
        self.assertEqual(clean[-2:], [sample(100), sample(101, "lost", None)])
        for ms in (-10, True, float("nan"), "private", 10**30):
            self.assertIsNone(summary([sample(1, ms=ms)])["latency_ms"])
        self.assertEqual(summary([sample(1), sample(2, "failed"), sample(3, "mismatch"),
                                  sample(4, "lost")]), dict(count=4, passed=1, rate=25, latency_ms=None))


class TrendView(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.w = open_window(example_state())
        self.addCleanup(close_window, self.w)
        self.w.account_id = self.w.state["selected"]

    def test_record_scope_and_legacy_record(self):
        w = self.w
        owner = w.account_id
        w.record_exit("interrupted")
        self.assertNotIn("route_samples", w.selected())
        w.record_exit("passed", latency_ms=224)
        self.assertEqual(set(w.selected()["exit_check"]), {"at", "result"})
        w.mode = "up"
        w.record_loss()
        self.assertEqual(w.selected()["exit_check"]["result"], "passed")
        w.record_exit("mismatch", latency_ms=33)
        w.mode = "stopping"
        w.record_loss()
        w.record_exit("failed")
        w.mode = "up"
        w.pending_account = w.state["accounts"][1]["id"]
        w.record_loss()
        w.record_exit("passed")
        w.account_id, w.pending_account = w.pending_account, None
        w.record_loss()
        w.record_exit("passed")
        w.account_id = owner
        w.mode = "idle"
        accounts = w.store.load()["accounts"]
        self.assertEqual([(r["result"], r["latency_ms"]) for r in accounts[0]["route_samples"]],
                         [("passed", 224), ("lost", None), ("mismatch", None)])
        self.assertNotIn("route_samples", accounts[1])
        w.goto(4)
        w.change_block("example.invalid", True)
        self.assertNotIn("route_samples", w.selected())

    def test_duplicate_delivery_not_confused_with_two_identical_checks(self):
        w = self.w
        w.mode = "up"
        owner = w.account_id
        token = w.route_token = object()
        check = dict(ip="1.1.1.1", probes=["a", "b"], latency_ms=33)
        for seq in (1, 1, 2, 1):
            w.receive_route("recheck", (token, owner, dict(check, sample_seq=seq)))
        w.receive_route("recheck", (object(), owner, dict(check, sample_seq=3)))
        w.receive_route("recheck", (token, "wrong", dict(check, sample_seq=3)))
        w.receive_route("failed", (token, owner, dict(message="app error")))
        w.receive_route("ended", (token, owner, {}))
        self.assertEqual([s["latency_ms"] for s in w.selected()["route_samples"]], [33, 33])

    def test_overview_live_updates_and_loss_survive_reload(self):
        w = self.w
        w.goto(1)
        w.mode = "testing"
        proof = dict(ip="1.1.1.1", probes=["a", "b"])
        w.on_event("verified", dict(proof, latency_ms=272, fp="", front="", port=12345))
        chart = w.route_trend.chart
        self.assertEqual(chart.stats["latency_ms"], 272)
        w.on_event("recheck", dict(proof, latency_ms=86))
        self.assertIs(w.route_trend.chart, chart)
        self.assertEqual(chart.stats["latency_ms"], 86)
        w.on_event("lost", {"message": "offline"})
        w.on_event("lost", {"message": "offline"})
        w.on_event("failed", {"message":"bad exit", "check_result":"mismatch", "observed":"9.9.9.9"})
        w.on_event("ended", {})
        records = read_state(w.store)["accounts"][0]["route_samples"]
        self.assertEqual([(s["result"], s["latency_ms"]) for s in records],
                         [("passed", 272), ("passed", 86), ("lost", None), ("mismatch", None)])
        self.assertEqual(summary(records)["rate"], 50)

    def test_overview_short_history_and_selection(self):
        w = self.w
        w.resize(890, 650)
        w.goto(1)
        settle()
        chart = w.route_trend.chart
        self.assertEqual(chart.focusPolicy(), Qt.NoFocus)
        self.assertIn("非 Ping", chart.toolTip())
        detail = w.route_trend.findChild(QLabel, "trendDetail")
        w.selected()["name"] = "账号名称" * 20
        w.selected()["route_samples"] = [sample(1)]
        w.update_overview()
        self.assertIn("第 1 次", detail.text())
        records = [sample(i, "failed" if i == 31 else "passed", 89+i) for i in range(60)]
        w.selected()["route_samples"] = records
        w.update_overview()
        settle()
        self.assertEqual(w.scroll.horizontalScrollBar().maximum(), 0)
        test = next(b for b in w.scroll.widget().findChildren(QPushButton) if b.text() == "一键测速")
        self.assertLess(test.mapTo(w.scroll.viewport(), QPoint(0,test.height())).y(), w.scroll.viewport().height())
        QTest.mouseClick(chart, Qt.LeftButton, pos=QPoint(round(chart._xs()[31]), 42))
        self.assertIn("核验失败", detail.text())
        QTest.keyClick(chart, Qt.Key_Right)
        self.assertIn("第 33 次", detail.text())
        QTest.keyClick(chart, Qt.Key_Home)
        self.assertIn("第 1 次", detail.text())
        QTest.keyClick(chart, Qt.Key_Escape)
        self.assertIn("第 60 次", detail.text())
        for widget in (chart, MiniTrend(records), MiniTrend([])):
            self.assertFalse(widget.grab().isNull())
        other = w.state["accounts"][1]
        panel = TrendPanel(other)
        self.assertEqual(panel.chart.samples, [])
        self.assertEqual(w.state["selected"], w.account_id)
