"""Manual quota reset and membership end dates, stored per account and service."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import os
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PySide6.QtCore import QDateTime, Qt, QTimer
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from claude_net import desktop
from claude_net.entitlements import TimesDialog, display_time, edit_card_times, product_for, set_times, validate_times
from claude_net.model import make_account, read_state, uid, validate_owners
from claude_net.store import Store
from claude_net.window import MainWindow


class TimeFormats(unittest.TestCase):
    def test_utc_instant_is_rendered_in_viewers_zone_and_rounded_to_next_minute(self):
        now=datetime(2031,2,6,23,58,tzinfo=timezone(timedelta(hours=8)))
        raw=int(datetime(2031,2,6,16,0,1,tzinfo=timezone.utc).timestamp())
        self.assertEqual(display_time("reset",raw,now),("2031-02-07 00:00","还有 3 分钟"))
        self.assertEqual(display_time("reset",raw,now.astimezone(timezone.utc)),
                         ("2031-02-06 16:00","还有 3 分钟"))

    def test_hours_days_and_missing_values(self):
        now=datetime(2030,1,1,tzinfo=timezone.utc)
        raw=int(now.timestamp())
        for secs,expected in [(60,"还有 1 分钟"),(3600,"还有 1 小时"),
                              (3660,"还有 1 小时 1 分钟"),(90000,"还有 1 天 1 小时")]:
            self.assertEqual(display_time("reset",raw+secs,now)[1],expected)
        for k in ("reset","expiry"):
            self.assertEqual(display_time(k,None,now),("未记录",""))

    def test_expiry_with_date_precision_uses_local_calendar_no_fabricated_time(self):
        local=datetime(2032,2,29,23,59,tzinfo=timezone(timedelta(hours=8)))
        self.assertEqual(display_time("expiry","2032-02-29",local),("2032-02-29","今天到期"))
        self.assertEqual(display_time("expiry","2032-03-01",local),("2032-03-01","还有 1 天"))
        self.assertEqual(display_time("expiry","2032-02-29",local+timedelta(minutes=1)),
                         ("2032-02-29","日期已过 · 待核实"))

    def test_past_and_exact_instant_require_confirmation(self):
        now=datetime(2030,1,1,12,tzinfo=timezone.utc)
        raw=int(now.timestamp())
        for offset in (-3600,-1,0):
            for key,s in (("reset","已到重置点 · 待核实"),("expiry","时间已过 · 待核实")):
                self.assertEqual(display_time(key,raw+offset,now)[1],s)

    def test_precision_and_field_schema(self):
        validate_times({"claude":{"reset":1900000000,"expiry":"2032-02-29"},
                        "gemini":{},"antigravity":{"expiry":1900000060}})
        for bad in ([],{"Google":{}},{"claude":{"cycle":1}},{"gemini":{"expiry":"2031-02-29"}},
                    {"antigravity":{"reset":"2032-01-01"}},{"claude":{"reset":True}},
                    {"gemini":{"expiry":9}}):
            with self.subTest(bad=bad),self.assertRaises(ValueError):validate_times(bad)

    def test_products_follow_apps_independently_of_browser(self):
        for name,keys in (("claude",("desktop","browser","chrome")),("gemini",("gemini_web","gemini_chrome")),
                          ("gpt",("gpt_web","gpt_chrome","gpt_app")),("antigravity",("antigravity",))):
            for k in keys:self.assertEqual(product_for(k),name)
        with self.assertRaises(ValueError):product_for("unknown")
        with self.assertRaises(ValueError):product_for("codex")


class ServiceTimeUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp=self.enterContext(tempfile.TemporaryDirectory(prefix="AI-times-"))
        self.enterContext(patch.dict(os.environ,{"LOCALAPPDATA":self.tmp}))
        if sys.platform == "darwin":
            self.enterContext(patch.dict(os.environ, {"HOME":str(Path(self.tmp).resolve())}))
            self.enterContext(patch("claude_net.mac_vault._key", return_value=b"A"*32))
        for name in ("chrome_executable","edge_executable"):
            self.enterContext(patch.object(desktop,name,return_value=Path(self.tmp)/"sample.exe"))
        sub=dict(id=uid(),name="QA",nodes=[dict(name="QA",type="http",port=443,server="sample.example")],
                 source="file",value="")
        a=make_account("A",sub["id"],"HTTPS","a.example",443,"","","1.1.1.1")
        b=make_account("B",sub["id"],"HTTPS","b.example",443,"","","8.8.8.8")
        a.pop("route");b.pop("route")
        self.a,self.b=a["id"],b["id"]
        self.original=dict(accounts=[a,b],selected=self.a,subscriptions=[sub])
        self.store=Store();self.store.save(self.original)
        self.w=self.open()
        self.addCleanup(self.close)

    def open(self):
        win=MainWindow(Store(self.store.path));win.goto(0);win.resize(890,650);win.show()
        self.app.processEvents()
        return win

    def close(self):
        if self.w:self.w.force_exit=True;self.w.close();self.w.deleteLater()
        self.app.processEvents()

    def click(self,name):
        btn=self.w.scroll.widget().findChild(QPushButton,name)
        self.assertIsNotNone(btn,name)
        btn.click();self.app.processEvents()

    def values(self):
        return tuple(self.w.scroll.widget().findChild(QLabel,"value_"+k).text()
                     for k in ("reset","expiry"))

    def edit(self,fn):
        errors=[]
        def act():
            d=self.app.activeModalWidget()
            try:
                self.assertIsInstance(d,TimesDialog)
                fn(d)
            except BaseException as e:
                errors.append(e)
                if d:d.reject()
        QTimer.singleShot(1,act)
        self.click("editServiceTimes")
        if errors:raise errors[0]

    def test_legacy_empty_fields_and_narrow_screen(self):
        self.assertEqual(self.values(),("未记录","未记录"))
        self.assertNotIn("service_times",read_state(self.store)["accounts"][0])
        page=self.w.scroll.widget()
        self.assertEqual(self.w.scroll.horizontalScrollBar().maximum(),0)
        a,b=(page.findChild(QLabel,"value_"+k) for k in ("reset","expiry"))
        row=a.parentWidget()
        self.assertEqual(row,b.parentWidget())
        self.assertLess(a.geometry().bottom(),b.geometry().top())

    def test_edit_both_times_and_reopen_from_encrypted_store(self):
        local=QDateTime.fromString("2034-11-07T08:45:00",Qt.ISODate)
        def save(d):
            for k in ("reset","expiry"):
                d.checks[k].setChecked(True)
            d.edits["reset"].setDateTime(local)
            d.edits["expiry"].setDateTime(local.addDays(30))
            d.date_only.setChecked(True);d.submit()
        self.edit(save)
        raw=read_state(self.store)["accounts"][0]["service_times"]["claude"]
        self.assertEqual(raw,{"reset":local.toSecsSinceEpoch(),"expiry":"2034-12-07"})
        self.assertNotIn(b"2034-12-07",self.store.path.read_bytes())
        self.close();self.w=self.open()
        self.assertEqual(self.values(),("2034-11-07 08:45","2034-12-07"))
        def inspect(d):
            self.assertTrue(d.checks["reset"].isChecked())
            self.assertTrue(d.checks["expiry"].isChecked())
            self.assertTrue(d.date_only.isChecked())
            self.assertEqual(d.edits["reset"].dateTime().toSecsSinceEpoch(),local.toSecsSinceEpoch())
            self.assertNotIn("HH",d.edits["expiry"].displayFormat());d.reject()
        self.edit(inspect)

    def test_cancel_single_field_clear_and_whole_product_clear(self):
        initial={"claude":{"reset":1800000000,"expiry":1900000020},"gemini":{"expiry":"2034-12-07"}}
        self.assertTrue(self.w.save(lambda s:s["accounts"][0].update(service_times=deepcopy(initial))))
        self.w.draw()
        def cancel(d):
            self.assertFalse(d.date_only.isChecked())
            for w in d.checks.values():w.setChecked(False)
            d.reject()
        self.edit(cancel)
        self.assertEqual(read_state(self.store)["accounts"][0]["service_times"],initial)
        def clear_reset(d):
            d.checks["reset"].setChecked(False);d.submit()
        self.edit(clear_reset)
        saved=read_state(self.store)["accounts"][0]["service_times"]
        self.assertEqual(saved,{"claude":{"expiry":1900000020},"gemini":initial["gemini"]})
        self.assertEqual(self.values()[0],"未记录")
        def clear_rest(d):
            d.checks["expiry"].setChecked(False);d.submit()
        self.edit(clear_rest)
        self.assertEqual(read_state(self.store)["accounts"][0]["service_times"],{"gemini":initial["gemini"]})
        self.assertEqual(self.values(),("未记录","未记录"))

    def select_entry(self,group,key):
        from PySide6.QtWidgets import QComboBox
        combo=self.w.scroll.widget().findChild(QComboBox,"entry_"+group)
        combo.activated.emit(combo.findData(key))

    def test_account_and_service_scoping_and_no_implicit_launch(self):
        def setup(state):
            for index,account in enumerate(state["accounts"]):
                account["service_times"]={k:{"expiry":f"203{index}-12-0{i}"}
                     for i,k in enumerate(("claude","gemini","antigravity"),1)}
        self.assertTrue(self.w.save(setup));self.w.draw()
        mac = sys.platform == "darwin"
        google = "gemini_chrome" if mac else "antigravity"
        with patch.object(self.w,"start") as launch,patch.object(self.w.session,"request") as request:
            for i,owner in enumerate((self.a,self.b)):
                if i:self.w.switch(owner)
                self.assertEqual(self.values()[1],f"203{i}-12-01")
                self.click("group_Google");self.assertEqual(self.values()[1],f"203{i}-12-02")
                self.select_entry("Google",google)
                self.assertEqual(self.values()[1], f"203{i}-12-02" if mac else f"203{i}-12-03")
                self.click("group_Claude");self.assertEqual(self.values()[1],f"203{i}-12-01")
                self.assertEqual(self.w.preference("target","desktop"),"browser" if mac else "desktop")
                self.select_entry("Claude","chrome" if mac else "browser");self.assertEqual(self.values()[1],f"203{i}-12-01")
                self.click("group_Google");self.assertEqual(self.w.preference("target","desktop"),google)
            launch.assert_not_called();request.assert_not_called()
        self.assertEqual(self.w.scroll.horizontalScrollBar().maximum(),0)

    def test_rebinding_network_preserves_times_and_stale_editor_cannot_write(self):
        self.assertTrue(self.w.save(lambda s:set_times(s,self.a,"gemini",{"expiry":"2034-07-01"})))
        prior=self.w.selected()
        change=make_account("renamed","","HTTPS","next.example",443,"","","8.8.4.4",existing=prior,
                            route="residential")
        self.assertEqual(change["service_times"],prior["service_times"])
        state=deepcopy(self.w.state)
        state["accounts"][0]=change;validate_owners(state)
        state["selected"]=self.b
        before=deepcopy(state)
        with self.assertRaises(ValueError):set_times(state,self.a,"gemini",{})
        self.assertEqual(state,before)

    def test_cancel_after_selection_changed_during_dialog(self):
        # UI guard also runs after exec(), before committing the owner's record.
        def external_switch(d):
            self.w.state["selected"]=self.b
            d.checks["expiry"].setChecked(True);d.submit()
        self.edit(external_switch)
        self.assertTrue(all("service_times" not in a for a in read_state(self.store)["accounts"]))

    def test_chatgpt_time_editor_persists_only_the_addressed_record(self):
        def seed(st):
            st["accounts"][0]["service_times"] = {"gpt":{"expiry":"2032-04-01"}}
            st["accounts"][1]["service_times"] = {"claude":{"expiry":"2030-03-20"}}
        self.assertTrue(self.w.save(seed))
        def edit(dialog):
            self.assertEqual(dialog.product, "gpt")
            self.assertIn("ChatGPT", dialog.windowTitle())
            dialog.checks["expiry"].setChecked(True)
            dialog.edits["expiry"].setDateTime(QDateTime.fromString("2033-06-09T12:00:00", Qt.ISODate))
            dialog.submit()
            return dialog.result()
        with patch.object(TimesDialog, "exec", edit):
            self.assertTrue(edit_card_times(self.w, self.b, "gpt"))
        state = read_state(self.store)
        self.assertEqual(state["selected"], self.a)
        self.assertEqual(state["accounts"][0]["service_times"], {"gpt":{"expiry":"2032-04-01"}})
        self.assertEqual(state["accounts"][1]["service_times"], {
            "claude":{"expiry":"2030-03-20"}, "gpt":{"expiry":"2033-06-09"}})

    def test_card_saves_noncurrent_account_and_keeps_other_service_changes(self):
        def edit(dialog):
            self.assertIn("B", [w.text() for w in dialog.findChildren(QLabel)])
            self.assertTrue(self.w.save(lambda st: st["accounts"][1].update(
                service_times={"claude":{"expiry":"2035-03-06"}})))
            dialog.record = {"expiry":"2036-07-24"}
            return TimesDialog.Accepted
        with patch.object(TimesDialog, "exec", edit), patch.object(self.w, "switch") as switch:
            self.assertTrue(edit_card_times(self.w, self.b, "gemini"))
            switch.assert_not_called()
        state = read_state(self.store)
        self.assertEqual(state["selected"], self.a)
        self.assertNotIn("service_times", state["accounts"][0])
        self.assertEqual(state["accounts"][1]["service_times"], {
            "gemini":{"expiry":"2036-07-24"}, "claude":{"expiry":"2035-03-06"}})

    def test_card_rejects_stale_selection_record_removal_and_shutdown(self):
        def changed_record():
            self.w.state["accounts"][1]["service_times"] = {"claude":{"expiry":"2036-04-05"}}
        scenarios = {
            "selected":lambda:self.w.state.update(selected=self.b),
            "removed":lambda:self.w.state["accounts"].pop(),
            "updated":changed_record,
            "switch":lambda:setattr(self.w, "pending_account", self.b),
            "stopping":lambda:setattr(self.w, "mode", "stopping"),
            "stop_failed":lambda:setattr(self.w, "mode", "stop_failed"),
            "closing":lambda:setattr(self.w, "closing", True),
        }
        for name, change in scenarios.items():
            with self.subTest(case=name):
                self.w.state = deepcopy(self.original)
                self.w.mode = "idle"
                self.w.closing = False
                self.w.pending_account = None
                def edit(dialog):
                    change()
                    dialog.record = {"expiry":"2036-07-24"}
                    return TimesDialog.Accepted
                with patch.object(TimesDialog, "exec", edit), patch.object(self.w, "warn"):
                    self.assertFalse(edit_card_times(self.w, self.b, "claude"))
                saved = read_state(self.store)
                self.assertEqual(saved["selected"], self.a)
                self.assertNotIn("service_times", saved["accounts"][1])
        self.w.closing = False
