"""No external requests: mock the resolver, exercise the real TCP loopback only."""
import json
import os
import socket
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch

from claude_net import checks as c


def answer():
    return {"Status":0,"TC":False,"Question":[{"name":"one.one.one.one.","type":1}],
            "Answer":[{"name":"one.one.one.one.","type":1,"data":"1.0.0.1"}]}


class ChecksTests(unittest.TestCase):
    def setUp(self):
        for name,value in (("_claude",("ok","desktop")),("_core",("ok","core")),
                           ("_wininet",(0,"",False)),("psutil.net_if_stats",{})):
            obj=patch("claude_net.checks."+name, return_value=value)
            obj.start()
            self.addCleanup(obj.stop)

    def test_disconnected_does_not_contact_resolver(self):
        with patch.object(c.http.client, "HTTPSConnection") as http, patch.object(c,"_owner") as listener:
            rows=c.run_checks()
            self.assertTrue(all(set(row)=={"name","status","detail"} for row in rows))
            self.assertTrue(all(row["status"] in ("ok","warn","fail","unknown") for row in rows))
            self.assertEqual([row["status"] for row in rows[-3:]],["unknown"]*3)
            listener.assert_not_called()
            http.assert_not_called()

    def test_only_local_manual_endpoints(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            sock.listen()
            port=sock.getsockname()[1]
            spec=f"http=127.0.0.1:{port};https=localhost:{port}"
            with patch.object(c,"_wininet",return_value=(1,spec,False)):
                self.assertEqual(c._system()[0],"ok")
            with patch.object(c,"_wininet",return_value=(1,spec,True)):
                self.assertEqual(c._system()[0],"warn")
        for bad in ("https://fake:SECRET@example.test:123","192.0.2.10:80","https=192.0.2.1:80",
                    "http=127.0.0.1:321;https=remote.invalid:443"):
            with patch.object(c,"_wininet",return_value=(1,bad,False)), patch.object(c.socket,"socket") as s:
                status,detail=c._system()
                self.assertEqual(status,"warn")
                self.assertNotIn("SECRET",detail)
                s.assert_not_called()

    def test_listener_scope_and_process_ownership(self):
        def listen(ip,pid=45):
            return NS(family=socket.AF_INET,status="LISTEN",laddr=NS(port=10225,ip=ip),pid=pid)
        core=Path("verge-mihomo.exe")
        with patch.object(c.psutil,"net_connections") as table, patch.object(c.psutil,"Process") as proc, \
             patch.object(c.engine,"_owns_listener",return_value=True), patch.object(c.engine,"find_core",return_value=core):
            proc.return_value.exe.return_value=str(core)
            proc.return_value.ppid.return_value=os.getpid()
            proc.return_value.pid=45
            proc.return_value.create_time.return_value=1.0
            for items in [[],[listen("0.0.0.0")],[listen("127.0.0.1"),listen("::")],[listen("127.0.0.1",None)]]:
                table.return_value=items
                with self.assertRaises(ValueError): c._owner(10225)
            table.return_value=[listen("127.0.0.1")]
            self.assertEqual(c._owner(10225),(45,1.0))
            control=listen("127.0.0.1")
            control.laddr.port=33021
            table.return_value=[listen("127.0.0.1"),control]
            self.assertEqual(c._owner(10225,manager_pid=os.getpid()),(45,1.0))
            control.laddr.ip="0.0.0.0"
            with self.assertRaises(ValueError): c._owner(10225)
            control.laddr.ip="127.0.0.1"
            proc.return_value.ppid.return_value=0
            with self.assertRaises(ValueError): c._owner(10225)

    def test_never_run_doh_on_arbitrary_local_service(self):
        with socket.socket() as sock, patch.object(c.http.client, "HTTPSConnection") as http:
            sock.bind(("127.0.0.1",0))
            sock.listen()
            rows=c.run_checks(sock.getsockname()[1])
            self.assertEqual(rows[-3]["status"],"fail")
            self.assertEqual(rows[-2]["status"],"unknown")
            http.assert_not_called()

    def test_dns_answer_must_match_exact_question_and_answers(self):
        self.assertTrue(c._valid_answer(answer()))
        for bad in [{"Status":False},{"Status":3},{"TC":True},{"Answer":[]},
                    {"Question":[{"name":"unrelated.example.","type":1}]},
                    {"Answer":[{"name":"one.one.one.one.","type":1,"data":"192.0.2.2"}]},
                    {"Answer":[{"name":"one.one.one.one.","type":28,"data":"1.1.1.1"}]}]:
            self.assertFalse(c._valid_answer({**answer(),**bad}))

    def test_https_is_tunneled_and_does_not_follow_redirects_or_leak_errors(self):
        with patch.object(c,"_owner",return_value=(123,1)), patch.object(c.http.client,"HTTPSConnection") as http:
            conn=http.return_value
            resp=conn.getresponse.return_value
            resp.status=200
            resp.getheader.return_value="application/dns-json; charset=utf-8"
            resp.read.return_value=json.dumps(answer()).encode()
            self.assertEqual(c.run_checks(58001)[-2]["status"],"ok")
            self.assertEqual(http.call_args.args,("127.0.0.1",58001))
            self.assertTrue(http.call_args.kwargs["context"].check_hostname)
            conn.set_tunnel.assert_called_once_with("1.1.1.1",443)
            self.assertEqual(conn.request.call_args.args[0],"GET")
            self.assertIn("name=one.one.one.one",conn.request.call_args.args[1])
            resp.status=302
            self.assertEqual(c.run_checks(58001)[-2]["status"],"fail")
            self.assertEqual(conn.request.call_count,2)
            conn.request.side_effect=OSError("SECRET")
            rows=c.run_checks(58001)
            self.assertEqual(rows[-2]["status"],"fail")
            self.assertNotIn("SECRET",str(rows))

    def test_detect_port_replacement_during_probe(self):
        with patch.object(c,"_owner",side_effect=[(1,1),(1,2)]), patch.object(c.http.client,"HTTPSConnection") as http:
            self.assertEqual(c.run_checks(58001)[-2]["status"],"unknown")
            http.return_value.request.assert_not_called()

    def test_tun_hint_not_asserted_as_protection(self):
        with patch.object(c.psutil,"net_if_stats",return_value={"Mihomo":NS(isup=True)}):
            self.assertEqual(c._tun()[0],"warn")
        self.assertEqual(c._tun()[0],"unknown")


if __name__=="__main__":
    unittest.main()
