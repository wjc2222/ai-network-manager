"""Offline discovery checks. Mock the process boundary and both HTTPS responses."""
from datetime import datetime
import os
from pathlib import Path
from threading import Event, get_ident
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QWidget

from claude_net import engine
from claude_net.dialogs import AccountForm
from claude_net.model import fingerprint
from claude_net.onboarding import SetupWizard, _Import
from claude_net.theme import CSS


NODE = dict(name="原名", type="http", server="front.example.org", port=443)
OTHER = dict(NODE, name="第二站", server="other.example.org")
UNAVAILABLE = dict(name="未支持的原名", type="example", unavailable="暂不支持此协议")
CATALOG = [dict(index=0), UNAVAILABLE, dict(index=1), dict(index=2)]
SUB = dict(id="a"*32, name="订阅甲", nodes=[NODE, dict(NODE, name="别名"), OTHER],
           catalog=CATALOG, expiry="2030-06-20")
HOME = dict(name="Residential", type="http", server="home.example.org", port=443,
            username="test-user", password="test-secret", tls=True)
IP = "8.8.8.8"


class DiscoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.host = QWidget()
        self.host.setStyleSheet(CSS)
        self.state = dict(subscriptions=[SUB], privacy=False)
        self.path = Path(__file__).resolve()
        self.enterContext(patch.object(engine, "find_core", return_value=self.path))
        self.enterContext(patch.object(engine.Engine, "alive", return_value=True))
        self.start = self.enterContext(patch.object(engine.Engine, "start", autospec=True))
        self.stop = self.enterContext(patch.object(engine.Engine, "stop", autospec=True))
        self.probe = self.enterContext(patch.object(engine, "_probe", return_value=IP))

    def tearDown(self):
        self.host.close()
        self.host.deleteLater()
        self.app.processEvents()

    def form(self, mode, wizard=False, existing=None):
        form = SetupWizard(self.host, self.state) if wizard else AccountForm(self.host, self.state, existing)
        form.show()
        form.name.setText("账号")
        if wizard:
            form.next_step()
        form.route.setCurrentIndex(form.route.findData(mode))
        if wizard:
            form.next_step()
        form.server.setText(HOME["server"])
        form.user.setText(HOME["username"])
        form.secret.setText(HOME["password"])
        self.app.processEvents()
        self.assertEqual(form.detect.isVisible(), mode != "subscription")
        return form

    def wait(self, dialog):
        for _ in range(200):
            QTest.qWait(5)
            if not dialog.running:
                return
        self.fail("GUI did not receive the simulated result")

    def detect(self, form):
        form.detect.click()
        dlg = form._discovery
        self.assertIsNotNone(dlg)
        self.wait(dlg)
        return dlg

    def test_no_empty_pin_except_for_private_discovery_and_subscription(self):
        for mode, front in (("residential", None), ("chain", NODE)):
            with self.assertRaises(engine.EngineError):
                engine.Engine(self.path, front, HOME, "", route=mode)
            form = self.form(mode)
            form.submit()
            self.assertIn("IPv4", form.error.text())
            self.assertFalse(hasattr(form, "result_data"))
            form.reject()
        with self.assertRaises(engine.EngineError):
            engine.Engine._for_discovery(self.path, NODE, None, route="subscription")
        for wizard in (False, True):
            form = self.form("subscription", wizard)
            form.detect_exit()
            self.assertFalse(form.discovery_pending())
            self.assertEqual(form.build_account()["expected"], "")
            form.reject()
        self.start.assert_not_called()

    def test_complete_chain_and_home_never_expose_general_proxy_or_auto_save(self):
        for wizard in (False, True):
            for mode in ("residential", "chain"):
                with self.subTest(wizard=wizard, route=mode):
                    form = self.form(mode, wizard)
                    if mode == "chain":
                        form.front.setCurrentIndex(4)
                    self.probe.reset_mock()
                    dlg = self.detect(form)
                    core, = self.start.call_args.args
                    self.assertIs(core, self.stop.call_args.args[0])
                    cfg = core._cfg
                    self.assertEqual(cfg["bind-address"], "127.0.0.1")
                    self.assertFalse(cfg["allow-lan"])
                    self.assertEqual(cfg["rules"][-1], "MATCH,REJECT")
                    self.assertEqual(self.probe.call_count, 2)
                    for host, _ in engine._PROBES:
                        self.assertIn("AND,((DOMAIN,"+host+"),(DST-PORT,443)),Residential", cfg["rules"])
                    home = cfg["proxies"][-1]
                    for key in ("server", "port", "username", "password", "tls"):
                        self.assertEqual(home[key], HOME[key])
                    if mode == "chain":
                        self.assertEqual(home["dialer-proxy"], "Front")
                        self.assertEqual(cfg["proxies"][0]["server"], OTHER["server"])
                    else:
                        self.assertEqual(len(cfg["proxies"]), 1)
                        self.assertNotIn("dialer-proxy", home)
                    self.assertFalse(hasattr(form, "result_data"))
                    self.assertEqual(form.ip.text(), "")
                    self.assertIn(IP, dlg.status.text())
                    dlg.confirm.click()
                    self.assertEqual(form.ip.text(), IP)
                    self.assertFalse(form.discovery_pending())
                    self.assertFalse(hasattr(form, "result_data"))
                    form.submit()
                    if wizard:
                        self.assertEqual(form.step, 3)
                        form.save_only.click()
                        self.assertFalse(form.launch_after)
                    self.assertEqual(form.result_data["expected"], IP)
                    self.assertEqual(form.result(), QDialog.Accepted)

    def test_invalid_disagreement_and_exceptions_keep_old_ip_and_do_not_retry_other_nodes(self):
        old = dict(route="chain", id="d"*32, name="账号", residential=HOME, expected="9.9.9.9",
                   last=fingerprint(OTHER), sub=SUB["id"], front="", blocked=["disabled.test"])
        form = self.form("chain", existing=old)
        for responses in ([IP, "1.1.1.1"], ["10.0.0.2"]*2, ["::1"]*2,
                          [IP, OSError(HOME["password"])]):
            self.probe.side_effect = responses
            self.start.reset_mock()
            dlg = self.detect(form)
            self.start.assert_called_once()
            core, = self.start.call_args.args
            self.assertEqual(core._cfg["proxies"][0]["server"], OTHER["server"])
            self.assertIn("DOMAIN,disabled.test,REJECT", core._cfg["rules"])
            self.assertNotIn(HOME["password"], dlg.status.text())
            self.assertFalse(dlg.confirm.isVisible())
            dlg.cancel.click()
            self.assertEqual(form.ip.text(), old["expected"])
        self.assertEqual(self.stop.call_count, 4)

    def test_user_confirmation_mask_and_stale_draft(self):
        self.state["privacy"] = True
        form = self.form("residential")
        dlg = self.detect(form)
        self.assertNotIn(IP, dlg.status.text())
        dlg.reveal.click()
        self.assertIn(IP, dlg.status.text())
        QTest.keyClick(dlg, Qt.Key_Escape)
        self.assertFalse(form.discovery_pending())
        self.assertEqual(form.ip.text(), "")
        dlg = self.detect(form)
        form.port.setValue(8443)
        dlg.confirm.click()
        self.assertEqual(form.ip.text(), "")
        self.assertIn("重新检测", form.error.text())
        self.host.discreet = True
        masked = self.form("residential")
        dlg = self.detect(masked)
        self.assertNotIn(IP, dlg.status.text())
        self.assertFalse(dlg.reveal.isVisible())
        dlg.reject()

    def test_cancellation_retains_owner_until_stop_and_blocks_duplicate_work(self):
        started, release = Event(), Event()
        worker_ids = []

        def delayed(core):
            worker_ids.append(get_ident())
            started.set()
            release.wait(2)

        self.start.side_effect = delayed
        form = self.form("chain", True)
        form.detect.click()
        self.assertTrue(started.wait(1))
        self.assertNotEqual(worker_ids, [get_ident()])
        dlg = form._discovery
        form.detect_exit()
        form.next_step()
        dlg.reject()
        self.assertTrue(form.discovery_pending())
        self.assertEqual(form.step, 2)
        release.set()
        self.wait(dlg)
        self.assertFalse(form.discovery_pending())
        self.assertEqual(form.ip.text(), "")
        self.start.assert_called_once()
        self.stop.assert_called_once()
        self.probe.assert_not_called()

    def test_stopping_failure_requires_retry_on_same_instance(self):
        self.stop.side_effect = [engine.EngineStopError("test"), None]
        form = self.form("residential")
        dlg = self.detect(form)
        self.assertTrue(form.discovery_pending())
        self.assertFalse(dlg.confirm.isVisible())
        self.assertIn("重试", dlg.cancel.text())
        dlg.cancel.click()
        self.wait(dlg)
        self.assertFalse(form.discovery_pending())
        self.assertEqual(form.ip.text(), "")
        self.assertEqual(self.stop.call_args_list[0], self.stop.call_args_list[1])
        self.start.assert_called_once()

    def test_catalog_order_alias_and_reject_unavailable_without_changing_pin(self):
        for wizard in (False, True):
            form = self.form("subscription", wizard)
            self.assertEqual([form.front.itemText(i) for i in (1, 3, 4)], ["原名", "别名", "第二站"])
            self.assertIn(UNAVAILABLE["name"], form.front.itemText(2))
            self.assertIsNone(form.front.itemData(2))
            form.front.setCurrentIndex(3)
            form.ip.setText(IP)
            with patch("claude_net.dialogs.unavailable_dialog") as info:
                form.front.setCurrentIndex(2)
                info.assert_called_once_with(form, UNAVAILABLE)
            self.assertEqual(form.front.currentIndex(), 3)
            self.assertEqual(form.ip.text(), IP)
            self.assertEqual(form.build_account()["front_alias"], "别名")
            form.front_eye.click()
            self.assertNotIn(UNAVAILABLE["name"], form.front.itemText(2))
            with patch("claude_net.dialogs.unavailable_dialog") as info:
                form.front.setCurrentIndex(2)
                self.assertNotIn(UNAVAILABLE["name"], info.call_args.args[1]["name"])
            self.assertEqual(form.build_account()["front_alias"], "别名")
            form.reject()

    def test_same_name_expiry_import_and_discreet(self):
        instant = int(datetime(2031, 5, 4, 9, 30).timestamp())
        additions = []

        def load(*args, metadata, **kwargs):
            metadata.update(expiry=instant, catalog=CATALOG)
            return SUB["nodes"], {}

        job = _Import()
        job.finished.connect(lambda sub, msg: additions.append(sub))
        job.run(load, SUB["name"], "url", "https://example.org", False)
        extra, = additions
        self.assertEqual(extra["catalog"], CATALOG)
        wizard = self.form("chain", True)
        wizard._source_form = QWidget(wizard)
        wizard._loaded(extra, "")
        self.assertEqual(wizard.sub.currentData(), extra["id"])
        self.assertIn("2030-06-20", wizard.sub.itemText(0))
        self.assertIn("2031-05-04 09:30", wizard.sub.itemText(1))
        self.assertIn(UNAVAILABLE["name"], wizard.front.itemText(2))
        self.state["subscriptions"].append(extra)
        self.host.discreet = True
        form = self.form("chain")
        form.sub.setCurrentIndex(1)
        self.assertEqual(form.sub.currentData(), extra["id"])
        self.assertEqual(form.sub.currentText(), "订阅 02")
        self.assertNotIn("2031", form.sub.itemData(1, Qt.ToolTipRole))

    def test_unavailable_click_keeps_previous_automatic_or_manual_front_for_detection(self):
        for wizard in (False, True):
            form = self.form("chain", wizard)
            for previous, expected in ((0, NODE), (4, OTHER)):
                form.front.setCurrentIndex(previous)
                with patch("claude_net.dialogs.unavailable_dialog") as info:
                    form.front.setCurrentIndex(2)
                    info.assert_called_once_with(form, UNAVAILABLE)
                self.assertEqual(form.front.currentIndex(), previous)
                dlg = self.detect(form)
                core, = self.start.call_args.args
                self.assertEqual(core._cfg["proxies"][0]["server"], expected["server"])
                dlg.cancel.click()
                self.assertEqual(form.ip.text(), "")
            form.reject()
