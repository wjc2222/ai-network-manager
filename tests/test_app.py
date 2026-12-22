import copy
import os
import queue
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PySide6.QtWidgets import QApplication,QPushButton,QLabel
from claude_net.model import *
from claude_net import engine
from claude_net.session import Session
from claude_net.store import Store
from claude_net.window import MainWindow,load_nodes
from claude_net.dialogs import AccountForm


def sample():
    nodes=[{"type":"http","name":"示例一","server":"front1.example.org","port":443,"tls":True},
           {"type":"http","name":"示例二","server":"front2.example.org","port":443,"tls":True}]
    s={"id":uid(),"name":"示例订阅","nodes":nodes,"source":"file","value":"test.yaml"}
    a=make_account("示例账号",s["id"],"HTTPS","exit.example.org",443,"","","1.1.1.1")
    return a,s


class Model(unittest.TestCase):
    def test_provider_paste(self):
        self.assertEqual(parse_residential_line("example.net:8123:alice:abc:123","HTTP"),("HTTP","example.net",8123,"alice","abc:123"))
        self.assertEqual(parse_residential_line("socks5://u:p%40ss@x.example:1080"),("SOCKS5","x.example",1080,"u","p@ss"))
        with self.assertRaisesRegex(ValueError,"无法识别"):parse_residential_line("private-value")
    def test_ids_and_change(self):
        a,s=sample();a["last"]=fingerprint(s["nodes"][1])
        self.assertEqual(candidates(a,s)[0],s["nodes"][1]);a["front"]=a["last"]
        self.assertEqual(len(candidates(a,s)),1)
        with self.assertRaises(ValueError):replace_subscription({"accounts":[a],"subscriptions":[s]},s["id"],s["nodes"][:1])
        a["id"]="../bad"
        with self.assertRaises(ValueError):account_dir(a)
    def test_no_private_exit(self):
        with self.assertRaises(ValueError):make_account("A","s","HTTP","server.example.org",443,"","","192.168.1.2")


class Sessions(unittest.TestCase):
    def test_fallback_verify_watchdog_stop(self):
        a,s=sample();events=queue.Queue();instances=[]
        class E:
            def __init__(self,exe,n,res,expected):
                self.n=n;self.dead=False;self.stopped=False;self.port=32000;instances.append(self)
            def start(self):return self.port
            def alive(self):return not self.dead
            def verify(self):
                if self.n["name"]=="示例一":raise engine.EngineError("模拟失败")
                return {"ip":"1.1.1.1","probes":["A","B"]}
            def stop(self):self.stopped=True
        st=Session(lambda name,data:events.put((name,data)),core=E,locate=lambda:"fake",interval=.1)
        st.start(a,s)
        def until(kind):
            end=time.monotonic()+5
            while time.monotonic()<end:
                k,d=events.get(timeout=2)
                if k==kind:return d
            self.fail(kind)
        try:
            self.assertEqual(until("verified")["front"],"示例二");self.assertTrue(instances[0].stopped)
            until("recheck");instances[1].dead=True;until("lost");until("verified")
        finally:st.stop();st.thread.join(5)
        self.assertTrue(all(i.stopped for i in instances));self.assertFalse(st.active)


class UI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_import_account_views_persistence(self):
        if sys.platform == "darwin":
            self.enterContext(patch("claude_net.mac_vault._key", return_value=b"A"*32))
            self.enterContext(patch("claude_net.desktop.edge_executable", return_value=Path("edge")))
        with tempfile.TemporaryDirectory() as folder:
            store=Store(Path(folder)/"state.dpapi");w=MainWindow(store);w.show()
            try:
                p=Path(folder)/"sub.yaml";p.write_text("proxies:\n- {name: Example, type: trojan, server: www.example.org, port: 443, password: demo}\n",encoding="utf8")
                w.import_task("本地测试","file",str(p))
                end=time.monotonic()+5
                while w.busy and time.monotonic()<end:self.app.processEvents();time.sleep(.01)
                self.assertEqual(len(w.state["subscriptions"]),1)
                d=AccountForm(w,w.state);d.name.setText("账号甲");d.server.setText("exit.example.org");d.ip.setText("1.1.1.1");d.submit()
                a=d.result_data;self.assertTrue(w.save(lambda st:st.update(accounts=[a],selected=a["id"])))
                for ix in range(len(w.pages)):
                    w.goto(ix);self.app.processEvents()
                    self.assertFalse(w.scroll.horizontalScrollBar().maximum()>0)
                w.goto(9)
                self.assertTrue(any(x.text()=="本机组件" for x in w.scroll.widget().findChildren(QLabel)))
                w.goto(0)
                target = "browser" if sys.platform == "darwin" else "desktop"
                self.assertTrue(w.scroll.widget().findChild(QPushButton,"launch_"+target).accessibleName().startswith("验证并打开 Claude"))
                self.assertEqual(read_state(store)["selected"],a["id"]);self.assertNotIn(b"example.org",store.path.read_bytes())
            finally:w.close()


if __name__=="__main__":unittest.main()
