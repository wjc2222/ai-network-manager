"""Independent browser launchers and the legacy extension component."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PySide6.QtWidgets import QApplication,QPushButton,QComboBox
from claude_net.window import MainWindow
from claude_net.targets import TARGETS
from claude_net.model import make_account,uid,read_state,account_dir,profile_root
from claude_net.dialogs import AccountForm
from claude_net.store import Store
from claude_net import desktop,checks,APP_NAME
from claude_net.browser_panel import BrowserPanel,extension_folder


class TargetSelection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt=QApplication.instance() or QApplication([])

    def setUp(self):
        folder=self.enterContext(tempfile.TemporaryDirectory())
        # UI tests do not require either browser to be installed on the test host.
        self.enterContext(patch.object(desktop,"chrome_executable",return_value=Path(folder)/"chrome.exe"))
        self.enterContext(patch.object(desktop,"edge_executable",return_value=Path(folder)/"msedge.exe"))
        self.enterContext(patch.dict(os.environ,{"LOCALAPPDATA":folder}))
        if sys.platform == "darwin":
            self.enterContext(patch.dict(os.environ, {"HOME": str(Path(folder).resolve())}))
            self.enterContext(patch("claude_net.mac_vault._key", return_value=b"A" * 32))
        sub=dict(id=uid(),name="test",source="file",value="",nodes=[dict(name="front",server="test.example",type="http",port=80)])
        a=make_account("A",sub["id"],"HTTP","a.example.org",80,"","","1.1.1.1")
        b=make_account("B",sub["id"],"HTTP","b.example.org",80,"","","8.8.8.8")
        b["target"]="browser"
        self.store=Store()
        self.store.save(dict(accounts=[a,b],selected=a["id"],subscriptions=[sub]))
        self.a,self.b=a,b
        w=self.w=MainWindow(self.store)
        w.goto(0)
        w.warn=Mock();w.ask=Mock(return_value=True)
        w.resize(890,650);w.show();self.qt.processEvents()
        self.addCleanup(self.close)

    def close(self):
        self.w.route_token=None
        self.w.mode="idle";self.w.close();self.qt.processEvents()

    def live_session(self, sess):
        sess.active=True
        self.w.mode="up"
        self.w.account_id=self.w.state["selected"]
        self.w.port=52123
        self.w.route_token=object()
        self.w.exit_generation=1

    def select_group(self,key):
        w=self.w
        b=w.scroll.widget().findChild(QPushButton,"group_"+TARGETS[key].service)
        if not b.isChecked(): b.click();self.qt.processEvents()

    def choose(self,key):
        self.select_group(key)
        w=self.w
        combo = w.scroll.widget().findChild(QComboBox, "entry_"+TARGETS[key].service)
        option = combo.findData(key)
        self.assertGreaterEqual(option,0)
        combo.setCurrentIndex(option)
        combo.activated.emit(option)
        self.qt.processEvents()
        self.assertEqual(w.preference("target","desktop"),key)
        self.assertEqual(w.scroll.horizontalScrollBar().maximum(),0)
        self.assertEqual(w.scroll.widget().findChild(QComboBox,"entry_"+TARGETS[key].service).currentData(),key)

    def test_legacy_and_per_account_target(self):
        w=self.w;self.assertEqual(w.windowTitle(),APP_NAME)
        keys = ("desktop","browser","gemini_web","gpt_web","gpt_app","antigravity")
        if sys.platform == "darwin":
            keys = ("browser", "gemini_web", "gpt_web", "gpt_app", "gemini_chrome")
            for key in ("desktop", "antigravity"):
                combo = w.scroll.widget().findChild(QComboBox, "entry_"+TARGETS[key].service)
                self.assertEqual(combo.findData(key), -1)
                self.assertFalse(combo.model().item(combo.count()-1).isEnabled())
        self.assertEqual(w.preference("target","desktop"),keys[0])
        for key in keys:
            self.choose(key)
            with patch.object(w,"start") as start:
                primary=w.scroll.widget().findChild(QPushButton, "launch_"+key)
                primary.click();start.assert_called_once_with(key)
        w.switch(self.b["id"]);self.assertEqual(w.preference("target","desktop"),"browser")
        self.choose("gemini_web")
        w.switch(self.a["id"]);self.assertEqual(w.preference("target","desktop"),keys[-1])
        data=read_state(self.store)
        self.assertEqual([a["target"] for a in data["accounts"]],[keys[-1],"gemini_web"])
        self.assertEqual([a["residential"]["server"] for a in data["accounts"]],["a.example.org","b.example.org"])

    def test_account_form_and_live_selection(self):
        w=self.w;self.choose("gemini_web")
        dlg=AccountForm(w,w.state,w.selected())
        self.assertEqual(dlg.target.currentData(),"gemini_web")
        key = "gemini_chrome" if sys.platform == "darwin" else "antigravity"
        dlg.target.setCurrentIndex(dlg.target.findData(key));dlg.submit()
        self.assertEqual(dlg.result_data["target"],key);dlg.deleteLater()
        with patch.object(w,"session") as sess:
            self.live_session(sess);w.draw();self.choose("browser")
            sess.request.assert_not_called()
            w.start("browser");sess.request.assert_called_once_with("browser",generation=1)
            sess.stop.assert_not_called()

    def test_legacy_directories_dont_overlap_new_targets(self):
        owner=account_dir(self.a)
        roots=[]
        for t in TARGETS.values():
            path=desktop._profile(owner/t.leaf,profile_root(),t.kind)
            roots.append(path)
            with self.assertRaises(desktop.DesktopError):
                desktop._profile(account_dir(self.b)/t.leaf,owner,t.kind)
        self.assertEqual(len(set(roots)),len(TARGETS))
        self.assertEqual(set(self.w.profile_check(self.a).values()),{"已绑定"})
        self.assertEqual(set(self.w.profile_check(self.b).values()),{"未创建"})
        ag=owner/"antigravity"
        args,env=desktop._params(ag,43210,"antigravity")
        self.assertEqual(env["USERPROFILE"],str(ag/".cnm-home"))
        self.assertIn("--proxy-server=http://127.0.0.1:43210",args)
        self.assertNotIn("CLAUDE_USER_DATA_DIR",env)

    def test_legacy_browser_authorization_requires_active_matching_owner(self):
        w=BrowserPanel()
        w.state=self.w.state;w.mode="idle";w.pending_account=None;w.bridge=None
        w.closing=False;w.session=Mock();w.log=Mock();w.draw=Mock()
        with patch("claude_net.browser_panel.BrowserBridge") as ctor,patch.object(w,"session") as sess:
            w.authorize_browser();ctor.assert_not_called()
            w.mode="up";w.port=3210;w.account_id=self.b["id"]
            w.authorize_browser();ctor.assert_not_called()
            w.account_id=self.a["id"]
            w.authorize_browser();sess.share_browser.assert_called_once_with(ctor.return_value,3210)
            w.authorize_browser();ctor.return_value.revoke.assert_called_once()
        self.assertTrue((extension_folder()/"manifest.json").is_file())

    def test_no_extension_actions_and_all_web_launch_buttons(self):
        w=self.w
        self.assertFalse(hasattr(w,"authorize_browser"))
        with patch.object(w,"session") as sess:
            self.live_session(sess)
            for tab,keys in (("browser",("chrome","browser")),("gemini_web",("gemini_chrome","gemini_web")),
                             ("gpt_web",("gpt_chrome","gpt_web"))):
                self.select_group(tab)
                for key in keys:
                    self.choose(key)
                    item=w.scroll.widget().findChild(QPushButton,"launch_"+key)
                    self.assertTrue(item.isEnabled())
                    item.click()
                    self.qt.processEvents()
                    sess.request.assert_called_once_with(key,generation=1);sess.request.reset_mock()
                    self.assertEqual(read_state(self.store)["accounts"][0]["target"],key)
                    self.assertEqual(w.scroll.horizontalScrollBar().maximum(),0)
            w.ask.assert_not_called()
            sess.share_browser.assert_not_called()

    def test_browser_choice_survives_account_and_app_switch(self):
        w=self.w
        self.choose("browser")
        with patch.object(w,"start") as start:
            self.choose("chrome")
            w.scroll.widget().findChild(QPushButton,"launch_chrome").click()
            start.assert_called_once_with("chrome")
        self.choose("gpt_app" if sys.platform == "darwin" else "desktop")
        self.select_group("gemini_web")
        self.choose("gemini_chrome")
        self.assertEqual(w.preference("target","desktop"),"gemini_chrome")
        w.switch(self.b["id"]);self.assertEqual(w.preferred_browser(),"Edge")
        w.launch_web("chrome",self.a["id"])
        self.assertEqual(w.preference("target","desktop"),"browser")
        w.switch(self.a["id"]);self.assertEqual(w.preferred_browser(),"Chrome")
        self.assertEqual(w.preference("target","desktop"),"gemini_chrome")
        with patch.object(w,"session") as sess:
            self.live_session(sess);w.start("webrtc")
            sess.request.assert_called_once_with("webrtc_chrome",generation=1)

    def test_missing_chrome_or_save_error_never_opens_a_different_browser(self):
        w=self.w
        with patch.object(desktop,"chrome_executable",side_effect=desktop.DesktopError("missing")),patch.object(w,"start") as start:
            self.choose("chrome")
            chrome=w.scroll.widget().findChild(QPushButton,"launch_chrome")
            self.assertFalse(chrome.isEnabled());chrome.click();start.assert_not_called()
            self.choose("browser")
            self.assertTrue(w.scroll.widget().findChild(QPushButton,"launch_browser").isEnabled())
        w.draw()
        with patch.object(w,"save",return_value=False),patch.object(w,"start") as start:
            combo=w.scroll.widget().findChild(QComboBox,"entry_Claude")
            combo.activated.emit(combo.findData("chrome"))
            self.assertIsNone(w.scroll.widget().findChild(QPushButton,"launch_chrome"))
            w.launch_entry("chrome",self.a["id"])
            start.assert_not_called()
            self.assertEqual(w.preference("target","desktop"),"browser")

    def test_environment_only_checks_chosen_app(self):
        with patch.object(checks,"_claude") as c,patch.object(checks,"_core",return_value=("ok","test")),patch.object(checks,"_edge",return_value=("ok","Edge")),patch.object(checks,"_antigravity",return_value=("ok","2.39.0")):
            for target in ("browser","gemini_web","antigravity","gpt_web","gpt_app"):
                self.assertEqual(checks.run_checks(None,target)[0]["name"],TARGETS[target].title)
            c.assert_not_called()
        with patch.object(checks,"_edge") as edge,patch.object(checks,"_chrome",return_value=("ok","Chrome")) as chrome:
            for target in ("chrome","gemini_chrome","gpt_chrome"):
                self.assertEqual(checks.run_checks(None,target)[0]["name"],TARGETS[target].title)
            edge.assert_not_called();self.assertEqual(chrome.call_count,3)

    def test_gpt_desktop_window_needs_edge_and_remembers_only_its_account(self):
        w = self.w
        self.choose("gpt_app")
        with patch.object(desktop, "edge_executable", side_effect=desktop.DesktopError("missing")), patch.object(w, "start") as start:
            w.draw()
            launch = w.scroll.widget().findChild(QPushButton, "launch_gpt_app")
            self.assertFalse(launch.isEnabled())
            launch.click()
            start.assert_not_called()
        w.switch(self.b["id"])
        self.select_group("gpt_web")
        self.assertEqual(w.preference("target", ""), "gpt_web")
        w.switch(self.a["id"])
        self.assertEqual(w.preference("target", ""), "gpt_app")
        self.assertEqual(w.scroll.horizontalScrollBar().maximum(), 0)
