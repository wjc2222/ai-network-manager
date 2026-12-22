"""Two synthetic accounts, queued events and the native IP disclosure control."""
import os, tempfile, time, threading
import sys
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QDialog
from claude_net.dialogs import AccountForm
from claude_net.window import MainWindow
from claude_net.model import make_account, uid, read_state, account_dir
from claude_net.store import Store
from claude_net import desktop, engine
from claude_net.proxy_pages import PendingCore, measure_route


class AccountIsolation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        settings = {"LOCALAPPDATA":self.tmp.name}
        if sys.platform == "darwin":
            settings["HOME"] = str(Path(self.tmp.name).resolve())
            self.enterContext(patch("claude_net.mac_vault._key", return_value=b"A"*32))
        self.env=patch.dict(os.environ,settings)
        self.env.start()
        self.store=Store()
        sid=uid()
        sub=dict(id=sid,name="测试订阅",nodes=[dict(name="fake",type="http",server="example.org",port=80)],source="file",value="")
        a=make_account("A",sid,"HTTP","a.example.org",8080,"a","synthetic-a","1.1.1.1")
        b=make_account("B",sid,"HTTP","b.example.org",8080,"b","synthetic-b","8.8.8.8")
        self.a,self.b=a,b
        self.store.save(dict(accounts=[a,b],selected=a["id"],subscriptions=[sub]))
        w=self.w=MainWindow(self.store)
        w.goto(0)
        w.warn=Mock();w.ask=Mock(return_value=True)
        w.show();self.app.processEvents()

    def tearDown(self):
        w=self.w
        w.route_token=w.task_token=w.pending_account=w.unclosed_test=None
        w.mode="idle";w.busy=False
        if w.session.active:w.session.stop()
        w.close();self.app.processEvents()
        self.env.stop();self.tmp.cleanup()

    def wait(self,fn):
        deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            self.app.processEvents()
            if fn():return
            time.sleep(.01)
        self.fail("UI timeout")

    def eye(self):
        return self.w.scroll.widget().findChild(QPushButton,"toggleHomeIP")

    def display(self):
        return self.w.scroll.widget().findChild(QLabel,"homeExitIP").text()

    def verified(self):
        w=self.w
        w.account_id=w.selected()["id"]
        w.on_event("verified",dict(ip=w.selected()["expected"],front="test",port=12345,
                                   probes=["probe1","probe2"],fp=""))

    def test_never_uses_configured_ip_as_measurement(self):
        w=self.w;w.state["privacy"]=False
        for mode in ("idle","testing","lost","failed","stopping","stop_failed"):
            w.actual="9.9.9.9";w.mode=mode;w.draw()
            self.assertNotIn(".",self.display())
            self.assertIsNone(self.eye())
        self.verified()
        self.assertEqual(self.display(),self.a["expected"])
        w.on_event("lost",dict(message="lost"))
        self.assertNotIn(".",self.display());self.assertIsNone(self.eye())
        w.on_event("ended",{})
        w.switch(self.b["id"])
        self.assertEqual(self.display(),"待检测")
        self.verified()
        self.assertEqual(self.display(),self.b["expected"])
        w.on_event("ended",{})
        self.assertEqual(self.display(),"待检测")

    def test_mismatch_display_is_temporary_private_and_owner_scoped(self):
        w=self.w;self.verified();self.eye().click()
        w.on_event("failed",dict(message="实测不符",observed="9.9.9.9"))
        w.on_event("ended",{})
        self.assertEqual(w.mode,"failed")
        self.assertNotIn("9.9.9.9",self.display())
        self.eye().click();self.assertEqual(self.display(),"9.9.9.9")
        self.assertNotIn("9.9.9.9",str(w.logs)+str(self.store.load()))
        w.switch(self.b["id"]);w.switch(self.a["id"])
        self.assertIsNone(self.eye());self.assertEqual(self.display(),"待检测")

    def test_edit_b_during_active_a_preserves_a_and_survives_reload(self):
        w=self.w;self.verified();w.goto(7)
        a_before=read_state(self.store)["accounts"][0]
        def edit(form):
            self.assertEqual(form.name.text(),"B")
            form.ip.setText("9.9.9.9");form.server.setText("new-b.example.org")
            form.secret.setText("new-synthetic");form.submit()
            return form.result()
        with patch.object(w,"session") as active,patch.object(AccountForm,"exec",edit):
            active.active=True
            actions=[x for x in w.scroll.widget().findChildren(QPushButton) if x.text()=="配置 IP"]
            self.assertEqual(len(actions),2);actions[1].click()
            active.stop.assert_not_called()
        saved=read_state(self.store)
        self.assertEqual(saved["accounts"][0],a_before)
        self.assertEqual(saved["accounts"][1]["expected"],"9.9.9.9")
        self.assertEqual(saved["accounts"][1]["residential"]["server"],"new-b.example.org")
        self.assertEqual(saved["accounts"][1]["residential"]["password"],"new-synthetic")
        self.assertEqual(w.mode,"up");self.assertEqual(w.actual,a_before["expected"])
        self.assertEqual(saved["selected"],self.a["id"])

    def test_account_ip_stays_on_one_line_at_minimum_width(self):
        w=self.w;w.resize(890,650)
        w.state["subscriptions"][0]["name"]="测试订阅"*20
        for privacy in (True,False):
            w.state["privacy"]=privacy;w.goto(7);self.app.processEvents()
            pins=w.scroll.widget().findChildren(QLabel,"accountPin")
            self.assertEqual(len(pins),2)
            for pin in pins:
                self.assertFalse(pin.wordWrap())
                self.assertGreaterEqual(pin.width(),pin.sizeHint().width())
            self.assertEqual(w.scroll.horizontalScrollBar().maximum(),0)

    def test_ip_toggle_is_local_and_times_out(self):
        w=self.w
        self.verified()
        original=self.store.path.read_bytes()
        self.assertNotIn(self.a["expected"],self.display())
        self.eye().click()
        self.assertEqual(self.display(),self.a["expected"])
        self.assertTrue(w.state.get("privacy",True))
        self.eye().click();self.assertNotIn(self.a["expected"],self.display())
        self.eye().click();w.reveal_timer.start(20)
        self.wait(lambda: self.a["expected"] not in self.display())
        self.eye().click();w.hide();w.show();self.app.processEvents()
        self.assertNotIn(self.a["expected"],self.display())
        self.eye().click();w.goto(2);w.goto(0)
        self.assertNotIn(self.a["expected"],self.display())
        self.assertEqual(self.store.path.read_bytes(),original)
        self.eye().click();w.switch(self.b["id"])
        self.assertNotIn(self.b["expected"],self.display())
        self.assertEqual(w.selected()["id"],self.b["id"])

    def test_space_twice_then_timeout_keeps_focus_and_scroll(self):
        w = self.w
        w.resize(w.minimumSize())
        self.verified()
        # Deliberately exercise a scrolling page even when the compact layout fits.
        w.scroll.widget().setMinimumHeight(w.scroll.viewport().height()+110)
        w.activateWindow()
        self.app.processEvents()
        eye = self.eye()
        eye.setFocus(Qt.TabFocusReason)
        w.scroll.ensureWidgetVisible(eye)
        self.app.processEvents()
        bar = w.scroll.verticalScrollBar()
        bar.setValue(bar.maximum() // 2)
        position = bar.value()
        self.assertGreater(position, 0)
        viewport = w.scroll.viewport()
        self.assertTrue(viewport.rect().contains(eye.mapTo(viewport, eye.rect().center())))
        for expected in (True, False, True):
            self.assertIs(w.focusWidget(), eye)
            QTest.keyClick(w.focusWidget(), Qt.Key_Space)
            self.app.processEvents()
            self.assertEqual(self.a["expected"] in self.display(), expected)
            self.assertEqual(eye.accessibleName(), "隐藏出口 IP" if expected else "显示出口 IP")
            self.assertEqual(eye.toolTip(), eye.accessibleName())
            self.assertEqual(bar.value(), position)
            self.assertIs(self.eye(), eye)
        w.reveal_timer.start(20)
        self.wait(lambda: self.a["expected"] not in self.display())
        self.assertIs(w.focusWidget(), eye)
        self.assertIs(self.eye(), eye)
        self.assertEqual(bar.value(), position)
        self.assertEqual(eye.accessibleName(), "显示出口 IP")

    def test_stale_eye_cannot_reveal_another_account_after_redraw(self):
        w = self.w
        self.verified()
        first_eye = self.eye()
        w.on_event("ended", {})
        w.switch(self.b["id"])
        self.verified()
        self.assertNotEqual(w.selected()["id"], self.a["id"])
        self.assertIsNot(self.eye(), first_eye)
        first_eye.click()
        self.assertNotIn(self.b["expected"], self.display())
        self.assertFalse(w.reveal_timer.isActive())

    def test_switch_clears_every_transient_and_preserves_account_settings(self):
        w=self.w
        initial = w.preference("target", "desktop")
        other = "chrome" if initial == "browser" else "browser"
        w.set_preference("target",other);w.set_preference("interval",120)
        w.change_block("example.org",True)
        w.logs=[("now","private")];w.filter_text="private";w.conn_kind="TCP";w.attempt="3"
        w.metrics={"connections":[{"host":"example.org"}]};w.manual={"DNS 路径":"ok"}
        w.last_env=[{"name":"test"}];w.history.append((1,2));w.speed_result={"download_mbps":21}
        w._proxy_times={"private":1};w._proxy_view={"query":"private"};w.confirmed=True
        w.switch(self.b["id"])
        self.assertEqual(w.selected()["residential"]["username"],"b")
        for key in ("logs","filter_text","metrics","manual","last_env","history","speed_result","_proxy_times","_proxy_view","confirmed","attempt"):
            self.assertFalse(getattr(w,key),key)
        self.assertEqual(w.preference("target","desktop"),initial)
        self.assertEqual(w.preference("interval",60),60)
        self.assertEqual(w.selected()["blocked"],[])
        w.switch(self.a["id"])
        self.assertEqual(w.preference("target","desktop"),other)
        self.assertEqual(w.preference("interval",60),120)
        self.assertEqual(w.selected()["blocked"],["example.org"])
        self.assertEqual(read_state(self.store)["selected"],self.a["id"])

    def test_stale_events_ignored_even_after_return_to_a(self):
        w=self.w;token=object()
        w.switch(self.b["id"]);w.switch(self.a["id"])
        w.route_token=object()
        w.receive_route("verified",(token,self.a["id"],{}))
        w.receive_route("ended",(w.route_token,self.b["id"],{}))
        self.assertIsNotNone(w.route_token)
        w.route_token=None
        done=Mock();w.on_task((token,self.a["id"],done),(True,"wrong"));done.assert_not_called()

    def test_switch_drains_tasks_and_never_delivers_result_to_b(self):
        w=self.w;release=threading.Event();done=Mock()
        w.testing_env=True;w.task(lambda:release.wait(2),done)
        w.switch(self.b["id"])
        self.assertEqual(w.selected()["id"],self.a["id"])
        release.set()
        self.wait(lambda:w.selected()["id"]==self.b["id"])
        done.assert_not_called()
        self.assertFalse(w.busy)

    def test_switch_needs_matching_shutdown_ack(self):
        w=self.w;owner=self.a["id"];token=w.route_token=object()
        with patch.object(w,"session") as session:
            session.active=True;w.mode="up"
            w.switch(self.b["id"]);session.stop.assert_called_once()
            self.assertEqual(w.selected()["id"],owner)
            session.active=False;w.receive_route("ended",(object(),owner,{}))
            self.assertEqual(w.selected()["id"],owner)
            w.receive_route("ended",(token,owner,{}))
            self.assertEqual(w.selected()["id"],self.b["id"])

    def test_failure_cancels_transfer_and_requires_explicit_retry(self):
        w=self.w;token=w.route_token=object()
        with patch.object(w,"session") as session:
            session.active=True;w.mode="up"
            w.switch(self.b["id"])
            w.receive_route("stop_failed",(token,self.a["id"],{"message":"未退出"}))
            self.assertIsNone(w.pending_account);self.assertEqual(w.mode,"stop_failed")
            w.switch(self.b["id"]);w.start("verify")
            self.assertEqual(w.selected()["id"],self.a["id"])
            session.start.assert_not_called()
            w.stop_line();self.assertEqual(session.stop.call_count,2)
            session.active=False;w.receive_route("ended",(token,self.a["id"],{}))
            self.assertEqual(w.selected()["id"],self.a["id"])

    def test_profile_replacement_blocks_switch(self):
        w=self.w
        path=account_dir(self.b)/"desktop"
        path.mkdir(parents=True)
        (path/"Cookies").write_bytes(b"unowned")
        w.switch(self.b["id"]);w.warn.assert_called_once()
        self.assertEqual(w.selected()["id"],self.a["id"])
        self.assertEqual((path/"Cookies").read_bytes(),b"unowned")

    def test_invalid_ids_and_deleted_owner_cannot_rebind(self):
        d=self.store.load()
        for value in [self.a["id"],"../bad","A"*32,""]:
            d["accounts"][1]["id"]=value;self.store.save(d)
            with self.assertRaises(ValueError):read_state(self.store)
        d["accounts"].pop();d["selected"]=self.b["id"];self.store.save(d)
        with self.assertRaises(ValueError):read_state(self.store)

    def test_pending_proxy_retained_on_cleanup_error(self):
        w=self.w
        with patch.object(engine,"Engine") as make,patch.object(engine,"find_core"):
            core=make.return_value;core.stop.side_effect=engine.EngineStopError("busy")
            with self.assertRaises(PendingCore) as err:
                measure_route(self.a,{},threading.Event())
            self.assertIs(err.exception.core,core)
            token=w.task_token=object()
            w.on_task((token,self.a["id"],Mock()),(False,err.exception))
            w.switch(self.b["id"])
            self.assertEqual(w.selected()["id"],self.a["id"])
            core.stop.side_effect=None;w.stop_line()
            self.assertIsNone(w.unclosed_test);self.assertEqual(w.mode,"idle")
