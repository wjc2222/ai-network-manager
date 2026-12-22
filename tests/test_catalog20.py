"""UI and routing boundaries for the 0.20 subscription flow. No external accounts."""
from copy import deepcopy
import os
import sys
from pathlib import Path
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
import yaml
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget, QLabel, QTableWidget
from claude_net import engine
from claude_net.catalog_rows import catalog_rows, unavailable_dialog
from claude_net.dialogs import AccountForm
from claude_net.discover_exit import DiscoverExit
from claude_net.node_delay import delay_targets
from claude_net.store import parse_subscription_report
from claude_net.verge_catalog import VergeScan
from claude_net.window import MainWindow
from test_account_cards import SampleStore, close_window, example_state


def example():
    return dict(name="相同服务商", source="file", value="a.yaml", verge_uid="A", nodes=[
        dict(name="东京 · 01",server="test.example.org",port=443,type="http")])


class CatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_complete_order_including_disabled_duplicates_and_credentials(self):
        node = example()["nodes"][0]
        invalid = dict(node, name="不可用", type="bogus", password="hidden_sample")
        rows = [node, invalid, dict(node,name="重复"), dict(node,name="同线路别名"),
                dict(node,name="重复"), dict(invalid,name="proxy.example.org:8888:test:dummy")]
        catalog = []
        nodes, stats = parse_subscription_report(yaml.safe_dump({"proxies": rows}).encode(),catalog=catalog)
        sub = dict(example(),id="a"*32,nodes=nodes,catalog=catalog)
        display = catalog_rows(sub)
        self.assertEqual([n["name"] for n in display[:-1]],[n["name"] for n in rows[:-1]])
        self.assertEqual([n["name"] for n in nodes],["东京 · 01","同线路别名"])
        self.assertEqual(stats["名称重复"],2)
        self.assertEqual(len(delay_targets([sub])),1)
        self.assertNotIn("dummy",repr(catalog))
        self.assertNotIn("hidden_sample",repr(catalog))
        host=QWidget()
        dialog=unavailable_dialog(host,dict(display[-1],name=rows[-1]["name"]))
        self.assertNotIn("dummy"," ".join(l.text() for l in dialog.findChildren(QLabel)))
        dialog.accept()
        host.close()

    def test_local_scan_once_per_start_and_idempotent_manual_reload(self):
        scan=VergeScan(tuple(dict(example(),value=f"{i}.yaml",verge_uid=str(i),expiry=f"2030-01-0{i}")
                             for i in range(1,5)))
        def settle():
            end=time.monotonic()+5
            while w.busy and time.monotonic()<end:
                QTest.qWait(15)
            self.assertFalse(w.busy)
        with patch("claude_net.local_sync.scan_verge",return_value=scan) as loader:
            w=MainWindow(SampleStore(dict(accounts=[],subscriptions=[],selected="")),scan_local=True)
            self.addCleanup(close_window,w)
            settle()
            w.goto(6)
            self.assertEqual(loader.call_count,1)
            self.assertEqual(len(w.state["subscriptions"]),4)
            before=deepcopy(w.state)
            w.scan_subscriptions()
            settle()
            self.assertEqual(w.state,before)
            loader.return_value=VergeScan(failed=1)
            w.scan_subscriptions()
            settle()
            self.assertEqual(w.state,before)

    def test_revealing_names_does_not_expose_ip_or_enable_shared_package(self):
        host=QWidget()
        with patch("claude_net.desktop_option.registered_packages",return_value=("OpenAI.Codex_123",)):
            form=AccountForm(host,dict(subscriptions=[dict(example(),id="a"*32)], mask_nodes=False))
            self.assertTrue(form._mask_ip)
            self.assertFalse(form.private)
            desktop=form.target.findText("ChatGPT Desktop",Qt.MatchStartsWith)
            self.assertGreaterEqual(desktop,0)
            self.assertFalse(form.target.model().item(desktop).isEnabled())
            self.assertIn("macOS" if sys.platform == "darwin" else "Codex",
                          form.target.itemData(desktop,Qt.ToolTipRole))
            form.front_eye.click()
            self.assertTrue(form._mask_ip)
            form.close()
        host.close()

    def test_route_diagram_and_actual_node_table_follow_node_privacy(self):
        from claude_net.model import fingerprint
        for private in (True,False):
            state=example_state()
            state.update(privacy=not private,hide_nodes=private)
            node=state["subscriptions"][0]["nodes"][0]
            state["subscriptions"][0]["catalog"] = [dict(name="不兼容",unavailable="示例",type="bad"),dict(index=0)]
            state["accounts"][0]["front"]=fingerprint(node)
            w=MainWindow(SampleStore(state))
            self.addCleanup(close_window,w)
            w.show()
            w.goto(5)
            QTest.qWait(25)
            page=w.scroll.widget()
            rows=page.findChild(QTableWidget,"proxyNodes")
            self.assertIsNotNone(rows)
            values=[rows.item(0,i).text() for i in range(rows.columnCount()) if rows.item(0,i)]
            text=[x.text() for x in page.findChildren(QLabel)]
            for labels in (text,values):
                self.assertEqual(node["name"] in labels,not private)
                self.assertEqual("节点 02" in labels,private)
            w.mode="up"
            w.goto(6)
            QTest.qWait(35)
            w.scroll.widget().findChild(QWidget,"nodeCard_0").click()
            dialog=self.app.activeModalWidget()
            self.assertIsNotNone(dialog)
            self.assertEqual(dialog.windowTitle(),"此节点暂不可用")
            dialog.accept()
            self.assertEqual(w.selected()["front"],fingerprint(node))
            w.clear_evidence()

    def test_stop_waits_for_probe_and_distinguishes_failed_cleanup(self):
        w=MainWindow(SampleStore(dict(accounts=[],subscriptions=[],selected="")))
        self.addCleanup(close_window,w)
        f=AccountForm(w,dict(subscriptions=[]))
        d=f._discovery=DiscoverExit(f,True)
        d.running=True
        self.assertEqual(w.discovery_status(cancel=True),"running")
        self.assertTrue(d.worker.cancel.is_set())
        d.worker.core=object()
        d.running=False
        self.assertEqual(w.discovery_status(),"stop_failed")
        d.worker.core=None
        f._discovery=None
        self.assertEqual(w.discovery_status(),"idle")
        f.close()

    def test_overview_keeps_previous_evidence_separate_from_live_connection(self):
        state=example_state()
        state["accounts"][0]["exit_check"]=dict(at=1800000000,result="passed")
        w=MainWindow(SampleStore(state))
        self.addCleanup(close_window,w)
        w.resize(890,650)
        w.show()
        w.goto(0)
        def tag(key):
            QTest.qWait(25)
            return w.scroll.widget().findChild(QLabel,key).text()
        self.assertEqual(tag("networkHeadline"),"线路未连接")
        self.assertIn("上次核验通过",tag("networkEvidence"))
        w.mode="up"
        w.last_check="12:23:34"
        w.account_id=w.selected()["id"]
        w.actual="192.0.2.1"
        w.front="x"*110
        w.draw()
        self.assertEqual(tag("networkHeadline"),"线路已连接")
        self.assertIn("12:23:34",tag("networkEvidence"))
        self.assertEqual(w.scroll.horizontalScrollBar().maximum(),0)
        w.mode="lost"
        w.draw()
        self.assertIn("中断",tag("networkHeadline"))
        self.assertNotIn("192.0.2",tag("homeExitIP"))
        self.assertIn("正在关闭",tag("networkEvidence"))
        w.clear_evidence()

    def test_delay_listener_allows_only_tls_probe(self):
        with patch.object(engine,"find_core",return_value=Path(__file__).resolve()):
            cfg=engine.Engine._for_delay(engine.find_core(),example()["nodes"][0])._cfg
        self.assertEqual(cfg["rules"][-2:],["AND,((DOMAIN,www.gstatic.com),(DST-PORT,443)),Subscription",
                                             "MATCH,REJECT"])
        self.assertFalse(cfg["tun"]["enable"])
        self.assertFalse(cfg["allow-lan"])
