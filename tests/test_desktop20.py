"""Responsive overview, Windows launcher and native tray artwork."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QFileInfo, QSize
from PySide6.QtWidgets import QApplication, QFrame, QPushButton, QSystemTrayIcon
from PySide6.QtTest import QTest

from claude_net import APP_NAME, APP_STEM
from claude_net.branding import ICON_SIZES, brand, tray_icon
from claude_net.dashboard import MODE
from claude_net.shortcuts import desktop_shortcut
from claude_net.window import MainWindow
from test_account_cards import SampleStore, close_window, example_state


class DesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"LOCALAPPDATA":tmp}))
        self.enterContext(patch.object(QSystemTrayIcon, "isSystemTrayAvailable", return_value=False))
        self.tmp = Path(tmp)

    def start(self, state):
        w = MainWindow(SampleStore(state))
        self.addCleanup(close_window,w)
        w.show()
        QTest.qWait(30)
        return w

    def test_home_size_and_links(self):
        w = self.start(example_state())
        for width,height in ((1150,795),(890,650),(1600,1020),(2040,1120),(1190,816)):
            w.resize(width, height)
            QTest.qWait(40)
            page = w.scroll.widget()
            self.assertEqual(w.scroll.horizontalScrollBar().maximum(),0)
            self.assertEqual(w.scroll.verticalScrollBar().maximum(),0)
            self.assertEqual(page.findChild(QFrame,"networkShortcuts").isVisible(), height>=790)
            self.assertEqual(page.findChild(QFrame,"profileShortcuts").isVisible(), height>=970)
            if height>=970:
                other = w.state["accounts"][1]
                with patch.object(w, "switch") as switch:
                    page.findChild(QFrame,"profileShortcuts").findChild(QPushButton).click()
                    switch.assert_called_once_with(other["id"])
        sid = w.selected()["sub"]
        page.findChild(QPushButton,"homeSubscription").click()
        self.assertEqual(w.navindex,6)
        self.assertEqual(w.node_view["sid"],sid)
        w.discreet = True
        w.goto(0)
        self.assertIsNone(w.scroll.widget().findChild(QFrame,"profileShortcuts"))

    def test_live_and_idle_share_the_viewport(self):
        w=self.start(example_state())
        for connected in (False,True):
            if connected:
                w.mode="up"
                w.app_open={"chrome"}
                w.history.append((1200,300))
                w.draw()
            for width,height in ((890,650),(1150,795),(1190,816),(1190,946),(1900,1360)):
                w.resize(width,height)
                QTest.qWait(35)
                self.assertEqual(w.scroll.verticalScrollBar().maximum(),0,(connected,width,height))
                self.assertEqual(w.scroll.horizontalScrollBar().maximum(),0)
                self.assertLessEqual(w.scroll.widget().findChild(QFrame,"liveRates").height(),45)
                self.assertEqual(w.scroll.widget().findChild(QFrame,"lineReadings").isVisible(),height>=1100)
        w.app_open.clear()
        w.mode="idle"

    def test_tall_overview_keeps_edits_scoped_to_service(self):
        w = self.start(example_state())
        w.resize(1620,1280)
        QTest.qWait(40)
        owner = w.selected()
        page = w.scroll.widget()
        edit = page.findChild(QPushButton,"editTimes_gpt")
        self.assertTrue(edit.isVisible())
        with patch("claude_net.dashboard.TimesDialog") as dialog:
            dialog.return_value.exec.return_value = 1
            dialog.return_value.record = dict(expiry="2032-01-28")
            edit.click()
            self.assertEqual(dialog.call_args.args[1],"gpt")
        self.assertEqual(w.selected()["id"],owner["id"])
        self.assertEqual(w.selected()["service_times"]["gpt"]["expiry"],"2032-01-28")
        self.assertEqual(w.selected()["service_times"].get("claude"),owner.get("service_times",{}).get("claude"))

    def test_preset_routes_do_not_save_on_cancel(self):
        w = self.start(dict(accounts=[],subscriptions=[],selected=""))
        w.resize(890,650)
        QTest.qWait(40)
        self.assertEqual(w.scroll.verticalScrollBar().maximum(),0)
        for mode in ("chain","subscription","residential"):
            shown = []
            def cancel(dialog):
                shown.append(dialog)
                return 0
            with patch("claude_net.window.SetupWizard.exec",new=cancel):
                w.scroll.widget().findChild(QPushButton,"preset_"+mode).click()
                d, = shown
                self.assertEqual(d.route.currentData(),mode)
                self.assertTrue(d.route_cards[mode].isChecked())
            self.assertFalse(w.state["accounts"])

    def test_tray_icons_follow_line_state(self):
        w = self.start(example_state())
        w.tray = QSystemTrayIcon(w)
        self.assertEqual({s.width() for s in brand(64).availableSizes()},set(ICON_SIZES))
        for px in (16,20,24,28,32,48):
            images = set()
            for mode in MODE:
                w.mode = mode
                w.sync_sidebar()
                self.assertEqual(w.tray.toolTip(), APP_NAME+" · "+MODE[mode])
                im = w.tray.icon().pixmap(QSize(px,px),1.0).toImage()
                self.assertEqual(im.size(),QSize(px,px))
                self.assertEqual(im.pixelColor(0,0).alpha(),0)
                self.assertEqual(im.pixelColor(px//2,px//2).alpha(),255)
                self.assertEqual(im,tray_icon(mode).pixmap(QSize(px,px),1.0).toImage())
                images.add(bytes(im.constBits()))
            self.assertEqual(len(images),4)
        w.mode = "idle"

    @unittest.skipUnless(os.name=="nt", "Windows only")
    def test_shortcut_repeated_and_unrelated_target_preserved(self):
        exe = self.tmp / (APP_STEM+".exe")
        exe.write_bytes(b"fixture")
        dest = self.tmp / "test-desktop"
        dest.mkdir()
        link, created = desktop_shortcut(exe,dest)
        self.assertTrue(created)
        self.assertIn("便携版",link.name)
        with patch("claude_net.shortcuts._installed",return_value=True):
            installed, added=desktop_shortcut(exe,dest)
            self.assertTrue(added)
            self.assertEqual(installed.name,APP_NAME+".lnk")
        self.assertEqual(Path(QFileInfo(str(link)).symLinkTarget()),exe)
        saved = link.read_bytes()
        self.assertEqual(desktop_shortcut(exe,dest),(link,False))
        other = dest / exe.name
        other.write_bytes(b"new")
        with self.assertRaises(FileExistsError):
            desktop_shortcut(other,dest)
        self.assertEqual(link.read_bytes(),saved)
        with patch("claude_net.window.launcher",return_value=exe), patch(
                "claude_net.shortcuts.QStandardPaths.writableLocation",return_value=str(dest)):
            w=self.start(example_state())
            w.goto(9)
            btn=w.scroll.widget().findChild(QPushButton,"createDesktopShortcut")
            btn.click()
            self.assertEqual(btn.text(),"已存在")
