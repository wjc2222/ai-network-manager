"""Route topology, reconnect and session-only IP pinning. All probes are synthetic."""
import queue
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from claude_net import desktop, engine
from claude_net.model import fingerprint
from claude_net.session import Session


def evidence(ip):
    return {"ip": ip, "probes": ["one.test", "two.test"]}


class RouteSessionTests(unittest.TestCase):
    def setUp(self):
        self.nodes = [dict(name=name, type="http", server=f"{name}.test", port=1234)
                      for name in ("first", "second")]
        self.sub = {"id":"e"*32, "nodes":self.nodes}
        self.landing = {"type":"http","server":"landing.test","port":4567}
        self.base = {"id":"a"*32, "sub":self.sub["id"], "front":"",
                     "residential":self.landing, "expected":"8.8.8.8"}
        self.subscription = dict(self.base, route="subscription", residential=None, expected="")
        self.residential = dict(self.base, route="residential", sub="")
        self.events = queue.Queue()
        self.created = []
        self.factory = Mock()
        self.apps = SimpleNamespace(DesktopError=desktop.DesktopError, ensure_stopped=Mock())
        self.session = Session(lambda k,d:self.events.put((k,d)), core=self.factory,
                               apps=self.apps, locate=lambda:"fixture")
        self.addCleanup(self.finish)

    def answers(self,*outcomes):
        for index,result in enumerate(outcomes):
            verify = Mock(side_effect=result) if isinstance(result,Exception) else Mock(return_value=evidence(result))
            self.created.append(SimpleNamespace(port=25000+index, start=Mock(), stop=Mock(),
                                                alive=Mock(return_value=True), verify=verify))
        self.factory.side_effect = self.created

    def wait(self,event):
        for _ in range(24):
            current, data = self.events.get(timeout=3)
            if current == event:
                return data
            if current in ("ended", "failed", "stop_failed"):
                self.fail(f"{current} before {event}: {data.get('message')}")
        self.fail(f"missing {event}")

    def finish(self):
        if self.session.thread is not None:
            self.session.stop()
            self.session.thread.join(3)
        self.assertFalse(self.session.active)

    def lose(self,index):
        self.created[index].alive.return_value=False
        self.session.request("check")
        self.wait("lost")

    def test_stale_ui_and_duplicate_manual_requests_after_reconnect(self):
        self.answers("8.8.8.8", "8.8.8.8")
        self.session.start(self.base, self.sub)
        old = self.wait("verified")["generation"]
        self.lose(0)
        new = self.wait("verified")["generation"]
        self.assertNotEqual(old, new)
        with self.assertRaises(ValueError):
            self.session.request("check", generation=old)
        entered, resume = threading.Event(), threading.Event()
        def slow():
            entered.set()
            resume.wait(3)
            return evidence("8.8.8.8")
        self.created[1].verify.side_effect = slow
        self.session.request("check", generation=new)
        self.assertTrue(entered.wait(2))
        self.session.request("check", generation=new)
        self.assertTrue(self.session.commands.empty())
        resume.set()
        self.assertTrue(self.wait("recheck")["manual"])
        self.assertEqual(self.created[1].verify.call_count, 2)

    def test_unverified_worker_rejects_requests_but_stop_remains_available(self):
        self.answers("8.8.8.8")
        entered, resume = threading.Event(), threading.Event()
        self.addCleanup(resume.set)
        def slow():
            entered.set()
            resume.wait(3)
            return evidence("8.8.8.8")
        self.created[0].verify.side_effect = slow
        self.session.start(self.base, self.sub)
        self.assertTrue(entered.wait(2))
        for cmd in ("desktop", ("site", 1), "check", "refresh", ("disconnect", 25000, "id")):
            with self.subTest(cmd=cmd), self.assertRaises(ValueError):
                self.session.request(cmd)
        self.session.request("stop", generation=999)
        resume.set()
        self.wait("ended")
        self.created[0].stop.assert_called_once()

    def test_same_port_recovery_discards_pending_launch_and_commands(self):
        self.enterContext(patch("claude_net.session.time")).monotonic.return_value = 100
        self.answers("8.8.8.8", "8.8.8.8")
        first, second = self.created
        second.port = first.port
        second.snapshot = Mock(return_value={})
        second.close_connection = Mock()
        self.apps.launch = Mock()
        self.apps.open_webcheck = Mock()
        self.apps.open_browser = Mock()
        entered, resume = threading.Event(), threading.Event()
        self.addCleanup(resume.set)
        def insufficient_evidence():
            entered.set()
            resume.wait(3)
            return {"ip": "8.8.8.8", "probes": ["one.test", "one.test"]}
        self.session.start(self.base, self.sub)
        old = self.wait("verified")["generation"]
        first.verify.side_effect = insufficient_evidence
        self.session.request("desktop", generation=old)
        self.assertTrue(entered.wait(2))
        cmds = (("site", 0), "refresh", "refresh", ("disconnect", second.port, "id"), "check")
        for cmd in cmds:
            self.session.request(cmd, generation=old)
        self.session.request("browser")  # Old API still binds at enqueue.
        resume.set()
        self.assertIn("两个独立探测点", self.wait("lost")["message"])
        new = self.wait("verified")["generation"]
        self.assertNotEqual(new, old)
        for cmd in (*cmds, "desktop", "webrtc_chrome"):
            with self.subTest(cmd=cmd), self.assertRaises(ValueError):
                self.session.request(cmd, generation=old)
        with self.assertRaises(ValueError):
            self.session.request(("disconnect", second.port+1, "id"), generation=new)
        bridge = Mock()
        with self.assertRaises(ValueError):
            self.session.share_browser(bridge, second.port, generation=old)
        bridge.grant.assert_not_called()
        self.session.request("check", generation=new)
        snap = self.wait("snapshot")
        self.assertEqual((snap["generation"],snap["port"]), (new,second.port))
        self.assertTrue(self.wait("recheck")["manual"])
        second.snapshot.assert_called_once()
        second.close_connection.assert_not_called()
        self.apps.launch.assert_not_called()
        self.apps.open_webcheck.assert_not_called()
        self.apps.open_browser.assert_not_called()
        self.assertEqual(second.verify.call_count, 2)
        self.session.request(("disconnect", second.port, "id"), generation=new)
        self.wait("snapshot")
        second.close_connection.assert_called_once_with("id")
        second.snapshot.side_effect = engine.EngineError("fixture")
        self.session.request("refresh", generation=new)
        self.assertEqual(self.wait("snapshot_unavailable"), dict(port=second.port, generation=new))
        self.session.share_browser(bridge, second.port, generation=new)
        bridge.grant.assert_called_once_with(second)

    def test_chain_legacy_signature_and_no_downgrade_on_exhaustion(self):
        self.answers(engine.EngineError("offline"),engine.EngineError("offline"))
        self.session.start(self.base,self.sub)
        self.assertIn("家宽",self.wait("failed")["message"])
        self.wait("ended")
        self.assertEqual(self.factory.call_args_list,[
            call("fixture",node,self.landing,"8.8.8.8") for node in self.nodes])
        for core in self.created:
            core.stop.assert_called_once_with()

    def test_residential_no_subscription_no_front_and_same_topology_on_restart(self):
        self.answers("8.8.8.8","8.8.8.8")
        with patch("claude_net.session.fingerprint",side_effect=AssertionError("no front")) as fp:
            self.session.start(self.residential,None)
            for i in range(2):
                result=self.wait("verified")
                self.assertEqual((result["front"],result["fp"]),("",""))
                if i==0:
                    self.lose(0)
            fp.assert_not_called()
        self.assertEqual(self.factory.call_args_list,[
            call("fixture",None,self.landing,"8.8.8.8",route="residential")]*2)
        self.created[0].stop.assert_called_once_with()

    def test_failed_residential_never_becomes_a_subscription(self):
        self.answers(engine.EngineError("offline"))
        self.session.start(self.residential,None)
        self.assertIn("家宽代理",self.wait("failed")["message"])
        self.wait("ended")
        self.factory.assert_called_once_with("fixture",None,self.landing,"8.8.8.8",route="residential")

    def test_subscription_does_not_lock_failed_candidates_and_pins_through_recovery(self):
        self.answers(engine.EngineError("offline"),"1.1.1.1","1.1.1.1")
        self.subscription["blocked"]=["deny.test"]
        self.session.start(self.subscription,self.sub)
        self.wait("attempt_failed")
        first=self.wait("verified")
        self.assertEqual(first["fp"],fingerprint(self.nodes[1]))
        self.lose(1)
        second=self.wait("verified")
        self.assertEqual(second["fp"],fingerprint(self.nodes[0]))
        self.assertEqual(first["ip"],second["ip"])
        options=dict(route="subscription",blocked=["deny.test"])
        self.assertEqual(self.factory.call_args_list,[
            call("fixture",self.nodes[0],None,"",**options),
            call("fixture",self.nodes[1],None,"",**options),
            call("fixture",self.nodes[0],None,"1.1.1.1",**options)])
        self.assertEqual(self.subscription["expected"],"")

    def test_recreated_core_cannot_change_pinned_ip_or_leak_it_to_next_account(self):
        self.answers("1.1.1.1","9.9.9.9","8.8.8.8")
        self.session.start(self.subscription,self.sub)
        self.wait("verified")
        self.lose(0)
        mismatch=self.wait("failed")
        self.assertEqual(mismatch["observed"],"9.9.9.9")
        self.assertNotIn("9.9.9.9",mismatch["message"])
        self.wait("ended")
        self.assertEqual(self.factory.call_count,2)
        self.assertEqual(self.factory.call_args.args[3],"1.1.1.1")
        self.session.start(dict(self.subscription,id="b"*32),self.sub)
        self.assertEqual(self.wait("verified")["ip"],"8.8.8.8")
        self.assertEqual(self.factory.call_args.args[3],"")

    def test_subscription_manual_mismatch_stops_instead_of_relearning(self):
        self.answers("1.1.1.1")
        self.session.start(self.subscription,self.sub)
        self.wait("verified")
        self.created[0].verify.return_value=evidence("9.9.9.9")
        self.session.request("verify")
        self.assertEqual(self.wait("failed")["observed"],"9.9.9.9")
        self.wait("ended")
        self.assertEqual(self.factory.call_count,1)
        self.created[0].stop.assert_called_once_with()

    def test_subscription_explicit_pin_is_passed_even_to_the_first_node(self):
        self.answers(engine.ExitMismatch("9.9.9.9"))
        self.session.start(dict(self.subscription,expected="1.1.1.1"),self.sub)
        self.wait("failed")
        self.wait("ended")
        self.factory.assert_called_once_with("fixture",self.nodes[0],None,"1.1.1.1",route="subscription")

    def test_invalid_mode_or_mixed_inputs_cannot_start_a_core(self):
        for mode in ("direct","DIRECT",None,[]):
            with self.assertRaisesRegex(ValueError,"线路模式"):
                self.session.start(dict(self.base,route=mode),self.sub)
        for account,sub in [(dict(self.base,route="subscription"),self.sub),
                            (dict(self.base,residential=None),self.sub),
                            (self.residential,self.sub),
                            (dict(self.residential,front="stale"),None)]:
            self.session.start(account,sub)
            self.wait("failed")
            self.wait("ended")
        self.factory.assert_not_called()


if __name__=="__main__":
    unittest.main()
