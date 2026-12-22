import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PySide6.QtWidgets import QApplication,QComboBox,QLabel,QPushButton
from claude_net.assessment import evaluate,observed
from claude_net.window import MainWindow
from claude_net.store import Store
from claude_net.model import make_account,uid

class Evidence(unittest.TestCase):
    def test_unknown_does_not_pass(self):
        self.assertEqual(observed("","1.1.1.1"),"unknown")
        self.assertEqual(observed("192.168.1.1","1.1.1.1"),"unknown")
        self.assertEqual(observed("1.1.1.1 8.8.4.4","1.1.1.1"),"fail")
        self.assertEqual(observed("1.1.1.1","1.1.1.1"),"ok")
        self.assertIn("异常",evaluate([],{"WebRTC":"fail"},True)[0])
        self.assertIn("未验证",evaluate([{"name":"DoH 解析","status":"ok"}],{},True)[0])
        with self.assertRaises(ValueError):observed("invalid input","1.1.1.1")

class Panels(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        if sys.platform == "darwin":
            self.enterContext(patch("claude_net.mac_vault.keychain_item", return_value=(0, b"M"*32)))
        self.win=w=MainWindow(Store(Path(self.tmp.name)/"local.dpapi"))
        n={"name":"demo","type":"http","server":"n.example.org","port":8443}
        s=dict(id=uid(),name="测试",nodes=[n],source="file",value="")
        a=make_account("测试账号",s["id"],"HTTPS","exit.example.org",443,"","","1.1.1.1")
        w.state.update(accounts=[a],selected=a["id"],subscriptions=[s])
        w.resize(890,650);w.show()
    def tearDown(self):
        self.win.mode="idle";self.win.close();self.tmp.cleanup()
    def test_navigation_and_rules(self):
        w=self.win
        for idx,name in enumerate(w.pages):
            w.goto(idx);self.app.processEvents()
            self.assertIn(name,[x.text() for x in w.scroll.widget().findChildren(QLabel)])
            self.assertEqual(w.scroll.horizontalScrollBar().maximum(),0,name)
        w.goto(4);w.change_block("*.example.org",True)
        self.assertEqual(w.store.load()["accounts"][0]["blocked"],["*.example.org"])
        w.change_block("*.example.org",False)
        self.assertEqual(w.selected()["blocked"],[])
    def test_snapshot_refresh_filters_and_disconnect(self):
        w=self.win;w.mode="up";w.port=51821;w.route_token=object()
        w.account_id=w.state["selected"];w.exit_generation=2
        snap=dict(connections=[dict(id="123",host="example.org",network="tcp",rule="Match",chains=["Residential"],upload=2048,download=8192)],rules=[],uploadTotal=1024,downloadTotal=2048)
        with patch.object(w,"session") as sess:
            sess.active=True;w.goto(3)
            w.on_event("snapshot",dict(port=w.port,generation=2,stamp=1,payload=snap))
            self.assertEqual(w.conn_table.rowCount(),1)
            w.find_conn.setText("other");self.assertEqual(w.conn_table.rowCount(),0)
            w.find_conn.setText("example");w.conn_table.selectRow(0)
            w.disconnect_selected();sess.request.assert_called_once_with(("disconnect",51821,"123"),generation=2)
            w.goto(1);w.on_event("snapshot",dict(port=w.port,generation=2,stamp=3,payload=dict(snap,downloadTotal=8192)))
            self.assertEqual(w.history[-1][0],3072);self.assertIn("3.0 KB/s",w.rates.text())
            w.on_event("snapshot",dict(port=w.port+1,generation=2,stamp=4,payload={}))
            self.assertEqual(w.metrics["downloadTotal"],8192)
        w.clear_evidence();self.assertFalse(w.metrics)
    def test_environment_buttons_and_report(self):
        w=self.win;w.goto(2)
        mac = sys.platform == "darwin"
        actions = {b.text() for b in w.scroll.widget().findChildren(QPushButton)}
        if mac:
            self.assertNotIn("判定标准与记录", actions)
            picker = w.scroll.widget().findChild(QComboBox, "sampleTarget")
            self.assertFalse(picker.isEnabled())
            self.assertEqual(picker.currentText(), "暂无受管窗口")
        else:
            self.assertIn("判定标准与记录", actions)
        w.scroll.widget().findChild(QPushButton,"hubTab_sites").click()
        prefix = "复制 " if mac else ""
        self.assertTrue({prefix + title for title in ("IP 综合","Claude 专项","Ping0","浏览器环境")}.issubset(
            {b.text() for b in w.scroll.widget().findChildren(QPushButton)}))
        w.scroll.widget().findChild(QPushButton,"hubTab_checks").click()
        with patch("claude_net.checks.run_checks",return_value=[dict(name="样本",status="ok",detail="已确认")]):
            w.run_env();end=time.monotonic()+4
            while w.busy and time.monotonic()<end:self.app.processEvents();time.sleep(.01)
        self.assertEqual(w.last_env[0]["status"],"ok")
