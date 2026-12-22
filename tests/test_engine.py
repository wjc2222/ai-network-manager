"""Only synthetic nodes. Integration traffic stays on loopback."""
import base64
import contextlib
import hashlib
import http.client
import json
import os
import re
import select
import socket
import socketserver
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from claude_net import engine as mod


def nodes():
    return ({"name":"fixture-front","type":"http","server":"front.example.com","port":8888},
            {"type":"http","server":"fixture.example.com","port":8899,
             "username":"sample-only","password":"synthetic-local-test"})


def hy2_node():
    return {"name":"fixture-HY2","type":"hysteria2","server":"front.example.net",
            "port":443,"password":"test-hy2-secret","skip-cert-verify":False,
            "sni":"front.example.net","alpn":["h3"],"ports":"25000-33000",
            "udp":True,"up":150,"down":300,"fingerprint":"bd"*32}


class ConfigTests(unittest.TestCase):
    def synthetic_engine(self, route, front, landing, expected):
        path=Path(__file__).resolve()
        with patch.object(mod,"find_core",return_value=path):
            return mod.Engine(path,front,landing,expected,route=route)

    def test_explicit_routes_do_not_add_fallbacks_or_mutate_sources(self):
        a,b=nodes()
        previous=json.dumps([a,b])
        self.assertEqual(mod._config(a,b,4000),mod._config(a,b,4000,route="chain"))
        for mode,front,landing,names in [
                ("chain",a,b,["Front","Residential"]),
                ("subscription",a,None,["Subscription"]),
                ("residential",None,b,["Residential"])]:
            with self.subTest(mode=mode):
                cfg=mod._config(front,landing,4000,["*.disabled.test"],route=mode)
                self.assertEqual([p["name"] for p in cfg["proxies"]],names)
                self.assertEqual([p.get("dialer-proxy") for p in cfg["proxies"]],
                                 [None,"Front"] if mode=="chain" else [None])
                self.assertTrue(all(p["udp"] is False for p in cfg["proxies"]))
                self.assertEqual(cfg["rules"],["NETWORK,UDP,REJECT","IP-CIDR6,::/0,REJECT,no-resolve",
                       "DOMAIN-SUFFIX,disabled.test,REJECT","MATCH,"+names[-1]])
                self.assertFalse(cfg["ipv6"])
                self.assertTrue(cfg["dns"]["respect-rules"])
                self.assertEqual(cfg["dns"]["nameserver"],[mod._DOH+"#"+names[-1]])
                self.assertEqual(cfg["dns"]["fallback"],[])
                self.assertNotIn("proxy-groups",cfg)
                self.assertNotIn("DIRECT",json.dumps(cfg))
                if mode=="subscription":
                    self.assertNotIn(b["password"],json.dumps(cfg))
                if mode=="residential":
                    self.assertNotIn(a["server"],json.dumps(cfg))
        self.assertEqual(json.dumps([a,b]),previous)

    def test_reject_partial_chains_mixed_topologies_and_invalid_single_nodes(self):
        a,b=nodes()
        for mode,front,landing in [
                ("chain",None,None),("chain",a,None),("chain",None,b),
                ("subscription",a,b),("subscription",a,{}),("subscription",None,None),
                ("subscription",{},None),("subscription",{**a,"dialer-proxy":"DIRECT"},None),
                ("subscription",{**a,"server":"127.0.0.1"},None),
                ("residential",a,b),("residential",{},b),("residential",None,None),
                ("residential",None,{}),("residential",None,hy2_node()),
                ("residential",None,{**b,"dialer-proxy":"Front"}),
                ("residential",None,{**b,"skip-cert-verify":True}),
                ("residential",None,{**b,"server":"192.168.0.40"}),
                ("DIRECT",a,b),("",a,b),(None,a,b),([],a,b)]:
            with self.subTest(mode=mode),self.assertRaises(mod.EngineError):
                mod._config(front,landing,4000,route=mode)
        with self.assertRaises(TypeError):
            mod._config(a,None,4000,(),"subscription")

    def test_expected_ip_rules_apply_to_each_route(self):
        a,b=nodes()
        for mode,front,landing in [("chain",a,b),("subscription",a,None),("residential",None,b)]:
            for bad in [None,False,0x08080808," ","127.0.0.1","192.168.12.1","224.0.0.1",
                        "2606:4700:4700::1111",*([] if mode=="subscription" else [""])]:
                with self.subTest(mode=mode,bad=bad),self.assertRaises(mod.EngineError):
                    self.synthetic_engine(mode,front,landing,bad)
            e=self.synthetic_engine(mode,front,landing,"8.8.8.8")
            with patch.object(e,"alive",return_value=True),patch.object(mod,"_probe",return_value="9.9.9.9"):
                with self.assertRaises(mod.ExitMismatch):e.verify()
            self.assertEqual(e._expected,"8.8.8.8")

    def test_subscription_learns_only_from_two_valid_probes_and_never_relaxes(self):
        e=self.synthetic_engine("subscription",nodes()[0],None,"")
        with patch.object(e,"alive",return_value=True):
            for answers in (["8.8.8.8","9.9.9.9"],["8.8.8.8",mod.EngineError("offline")],
                            ["127.0.0.1"]*2,["224.0.0.1"]*2,["::1"]*2,["not-an-ip"]*2):
                with patch.object(mod,"_probe",side_effect=answers):
                    with self.assertRaises(mod.EngineError):e.verify()
                    self.assertIsNone(e._expected)
            with patch.object(mod,"_probe",return_value="8.8.8.8"), \
                    patch.object(mod,"_PROBES",(("same.test","/"),("same.test","/"))):
                with self.assertRaises(mod.EngineError):e.verify()
                self.assertIsNone(e._expected)
            with patch.object(mod,"_probe",return_value="8.8.8.8"):
                self.assertEqual(e.verify()["ip"],"8.8.8.8")
                self.assertTrue(e.verify()["ok"])
            e.stop()
            with patch.object(mod,"_probe",return_value="9.9.9.9"):
                with self.assertRaises(mod.ExitMismatch) as error:e.verify()
                self.assertEqual(error.exception.observed,"9.9.9.9")
                self.assertNotIn("9.9.9.9",str(error.exception))
            self.assertEqual(e._expected,"8.8.8.8")
        self.assertIsNone(self.synthetic_engine("subscription",nodes()[0],None,"")._expected)

    def test_blocklist_injection_and_probe_protection(self):
        self.assertEqual(mod.normalize_blocked(["Example.org.",".sub.example.org","*.sub.example.org"]),
                         ["example.org","*.sub.example.org"])
        self.assertEqual(mod.normalize_blocked(["例子.测试"]),["xn--fsqu00a.xn--0zwm56d"])
        for entry in ("*","*.org","direct","api.ipify.org","*.ipify.org",".amazonaws.com",
                      "checkip.amazonaws.com.","a.io,MATCH,DIRECT","proxy.dev:8080",
                      "https://example.org/","foo.example\nDIRECT","a.*.com","*..x.y",
                      "user@host.test","127.0.0.1","1.1.1.1","abc.com/any","a.test.."):
            with self.subTest(entry=entry),self.assertRaises(mod.EngineError):
                mod.normalize_blocked([entry])
        with self.assertRaises(mod.EngineError):mod.normalize_blocked("bad.example")
        rules=mod._config(*nodes(),1234,["x.test","*.a.test"])["rules"]
        self.assertEqual(rules[-3:],["DOMAIN,x.test,REJECT","DOMAIN-SUFFIX,a.test,REJECT","MATCH,Residential"])

    def test_redaction_of_raw_connection_records(self):
        row={"id":"a5d65e48-96d5-42dc-bb69-772afc84b5a3","metadata":{"type":"HTTPS","network":"tcp",
             "host":"https://private:pw@host.example/u","sourceIP":"sensitive","processPath":"private"},
             "start":"private","rule":"private:pw","chains":["Front","private:pw","Residential"],
             "metadataExtra":"private","upload":-1,"download":"bogus"}
        classified=mod._visible_connection(row,set())
        self.assertNotIn("private",str(classified))
        self.assertNotIn("sensitive",str(classified))
        self.assertEqual(classified["host"],"")
        self.assertEqual(classified["chains"],["Front","Residential"])
        row["chains"]=["Subscription","private:pw"]
        self.assertEqual(mod._visible_connection(row,set())["chains"],["Subscription"])
        row["metadata"]["host"]="front.example.net"
        self.assertEqual(mod._visible_connection(row,{"front.example.net"})["host"],"")
        row["metadata"]["type"]="Inner"
        self.assertIsNone(mod._visible_connection(row,set()))

    def test_hy2_front_only(self):
        _,b=nodes();a=hy2_node()
        cfg=mod._config({**a,"hop-interval":30,"obfs":"salamander","obfs-password":"fixture"},b,19011)
        front,landing=cfg["proxies"]
        self.assertEqual(front["ports"],a["ports"])
        self.assertEqual(front["fingerprint"],a["fingerprint"])
        self.assertFalse(front["skip-cert-verify"])
        self.assertFalse(front["udp"])
        self.assertFalse(landing["udp"])
        self.assertEqual(cfg["rules"][0],"NETWORK,UDP,REJECT")
        self.assertNotIn("mixed-port",cfg)
        self.assertNotIn("socks-port",cfg)
        for mutation in [{"ports":"53,443"},{"ports":"0-20"},{"ports":"2-60230"},
                         {"ports":"54-21"},{"ports":"60000-70000"},{"hop-interval":1},
                         {"skip-cert-verify":True},{"tls":False},{"fingerprint":"ff"},
                         {"alpn":["h2"]},{"password":""},{"realm-opts":{"enable":True}},
                         {"obfs":"salamander"},{"obfs-password":"unpaired"},{"down":"bogus"}]:
            with self.subTest(changes=list(mutation)),self.assertRaises(mod.EngineError):
                mod._config({**a,**mutation},b,19011)
        with self.assertRaises(mod.EngineError): mod._config(b,a,19011)
        with self.assertRaises(mod.EngineError):
            mod._config(a,{**b,"server":a["server"],"port":30000},19011)

    def test_chain_and_dns(self):
        a,b=nodes()
        cfg=mod._config(a,b,19777)
        self.assertEqual(cfg["rules"],["NETWORK,UDP,REJECT","IP-CIDR6,::/0,REJECT,no-resolve",
                                       "MATCH,Residential"])
        self.assertFalse(cfg["allow-lan"])
        self.assertFalse(cfg["tun"]["enable"])
        self.assertEqual(cfg["external-controller"],"")
        self.assertEqual(cfg["dns"]["listen"],"")
        self.assertEqual(cfg["dns"]["fallback"],[])
        self.assertTrue(all(x.startswith("https://") and x.endswith("#Residential")
                            for x in cfg["dns"]["nameserver"]))
        self.assertTrue(all(x.startswith("https://") for x in cfg["dns"]["proxy-server-nameserver"]))
        self.assertEqual([p["udp"] for p in cfg["proxies"]],[False,False])
        self.assertEqual(cfg["proxies"][1]["dialer-proxy"],"Front")
        self.assertNotIn("dialer-proxy",cfg["proxies"][0])
        self.assertEqual(a["name"],"fixture-front")

    def test_injection_and_unsafe_nodes(self):
        a,b=nodes()
        for mutation in [{"dialer-proxy":"Residential"},{"skip-cert-verify":True},
                         {"skip-cert-verify":"false"},{"certificate":"C:/secret.pem"},
                         {"ws-opts":{"v2ray-http-upgrade":True}},{"udp":"malicious","type":"direct"},
                         {"server":"localhost"},{"server":"127.0.0.1"},{"server":"192.168.0.25"},
                         {"server":"good.example/path"},{"server":"a.example\nfoo"},
                         {"port":True},{"password":"x\r\nProxy-Authorization: private"}]:
            with self.subTest(fields=list(mutation)),self.assertRaises(mod.EngineError):
                mod._config({**a,**mutation},b,10101)
        with self.assertRaises(mod.EngineError):
            mod._config(a,{**b,"port":a["port"],"server":a["server"]},10101)

    def test_https_socks_vless_ws_strict_cert(self):
        _,b=nodes()
        a={"type":"vless","server":"front.example.com","port":443,
           "uuid":"d8c698ca-53d5-4025-8fa7-9d63d8706b7c","network":"ws",
           "tls":True,"servername":"edge.example.com","skip-cert-verify":False,
           "ws-opts":{"path":"/ws","headers":{"Host":"edge.example.com"}}}
        self.assertEqual(mod._config(a,{**b,"type":"https"},1)["proxies"][1]["tls"],True)
        self.assertEqual(mod._config(a,{**b,"type":"socks5","udp":True},1)["proxies"][1]["udp"],False)
        with self.assertRaises(mod.EngineError):
            mod._config({**a,"ws-opts":{"headers":{"Host":"bad\r\nFoo: x"}}},b,1)

    def test_double_check_requires_both_exact(self):
        with patch.object(mod.Engine,"alive",return_value=True):
            engine=object.__new__(mod.Engine)
            engine._expected="8.8.8.8"; engine.port=5432; engine._lock=threading.RLock()
            with patch.object(mod,"_probe",side_effect=["8.8.8.8","8.8.8.8"]) as f:
                self.assertTrue(engine.verify()["ok"])
                self.assertEqual([c.args[1] for c in f.call_args_list],
                                 ["api.ipify.org","checkip.amazonaws.com"])
            with patch.object(mod,"_probe",side_effect=["8.8.8.8","9.9.9.9"]):
                with self.assertRaises(mod.EngineError): engine.verify()
            with patch.object(mod,"_probe",side_effect=["8.8.8.8",mod.EngineError("offline")]):
                with self.assertRaises(mod.EngineError): engine.verify()
            with patch.object(mod,"_probe",side_effect=["9.9.9.9","9.9.9.9"]) as f:
                with self.assertRaises(mod.ExitMismatch) as err:engine.verify()
                self.assertEqual(err.exception.observed,"9.9.9.9")
                self.assertNotIn("9.9.9.9",str(err.exception))
                self.assertEqual(f.call_count,2)
            for value in ("127.0.0.1","10.1.2.3","224.0.0.1","2606:4700:4700::1111"):
                with patch.object(mod,"_probe",return_value=value):
                    with self.assertRaises(mod.EngineError) as err:engine.verify()
                    self.assertNotIsInstance(err.exception,mod.ExitMismatch)


def head(sock):
    buf=b""
    while b"\r\n\r\n" not in buf and len(buf)<16000:
        part=sock.recv(4096)
        if not part: break
        buf+=part
    return buf


class _Fixture(socketserver.ThreadingTCPServer):
    allow_reuse_address=True
    daemon_threads=True
    def handle_error(self,*args):
        pass  # A connection closed by the deliberate failure test.


@contextlib.contextmanager
def mock_server(handler):
    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            self.request.settimeout(3)
            handler(self.request)
    with _Fixture(("127.0.0.1",0),Handler) as srv:
        t=threading.Thread(target=srv.serve_forever,kwargs={"poll_interval":.03},daemon=True);t.start()
        try: yield srv.server_address[1]
        finally: srv.shutdown(); t.join(1)


@contextlib.contextmanager
def scratch_home():
    home=tempfile.TemporaryDirectory(prefix="ClaudeNet-test-hy2-")
    try:yield home.name
    finally:
        for i in range(40):
            try:
                home.cleanup()
                break
            except PermissionError:
                if i==39:raise
                time.sleep(.05)


@unittest.skipUnless(sys.platform in ("win32", "darwin"), "requires a supported OS and Mihomo core")
class CoreIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try: cls.core=mod.find_core()
        except mod.EngineError as e: raise unittest.SkipTest(str(e))

    def test_installed_core_loads_exact_rules_and_nodes_for_all_modes(self):
        from claude_net import checks

        a,b=nodes()
        for mode,front,land,expected,names in [
                ("chain",a,b,"8.8.8.8",["Front","Residential"]),
                ("subscription",a,None,"",["Subscription"]),
                ("residential",None,b,"8.8.8.8",["Residential"])]:
            with self.subTest(mode=mode),contextlib.ExitStack() as stack:
                e=mod.Engine(self.core,front,land,expected,blocked=["*.blocked.test"],route=mode)
                stack.callback(e.stop)
                e.start()
                self.assertEqual(checks._owner(e.port)[0], e._proc.pid)
                snap=e.snapshot()
                self.assertEqual([r["proxy"] for r in snap["rules"]],["REJECT"]*3+[names[-1]])
                self.assertEqual([r["type"] for r in snap["rules"]],["Network","IPCIDR","DomainSuffix","Match"])
                visible=e._request("/proxies")["proxies"]
                self.assertEqual(set(visible)&{"Front","Residential","Subscription"},set(names))
                self.assertTrue(e.alive())

    def test_one_shot_probes_load_strict_rules_in_bundled_mihomo(self):
        front,home=nodes()
        for core, outbound, count in ((mod.Engine._for_delay(self.core,front),"Subscription",1),
                         (mod.Engine._for_discovery(self.core,front,home,route="chain"),"Residential",2)):
            with self.subTest(outbound=outbound),contextlib.ExitStack() as stack:
                stack.callback(core.stop)
                core.start()
                rules=core._request("/rules")["rules"]
                self.assertEqual([r["proxy"] for r in rules],["REJECT","REJECT"]+[outbound]*count+["REJECT"])
                self.assertEqual(rules[-1]["type"],"Match")

    def test_authenticated_controller_rules_and_connection_scope(self):
        requests=[]
        def front(sock):
            sock.settimeout(8)
            if not head(sock).startswith(b"CONNECT 127.0.0.1:8899 "):return
            sock.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            requests.append(head(sock))
            sock.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            while True:
                data=sock.recv(4)
                if not data:return
                sock.sendall(data)
        with mock_server(front) as fport,contextlib.ExitStack() as stack:
            def spawn():
                e=mod.Engine(self.core,*nodes(),"8.8.8.8",blocked=["exact.test","*.blocked.test"])
                e._cfg["proxies"][0].update(server="127.0.0.1",port=fport)
                e._cfg["proxies"][1]["server"]="127.0.0.1"
                stack.callback(e.stop)
                with self.assertRaises(mod.EngineError):e.snapshot()
                e.start()
                self.assertTrue(mod._owns_listener(e._proc.pid,e.port,e._control))
                self.assertNotEqual(e.port,e._control)
                self.assertNotIn(e._secret," ".join(e._proc.args))
                return e
            first,second=spawn(),spawn()
            self.assertNotEqual(first._secret,second._secret)
            self.assertNotEqual(first._control,second._control)
            for auth in ({},{"Authorization":"Bearer "+second._secret}):
                client=http.client.HTTPConnection("127.0.0.1",first._control,timeout=2)
                try:
                    client.request("GET","/connections",headers=auth)
                    self.assertIn(client.getresponse().status,(401,403))
                finally:client.close()
            s=first.snapshot()
            self.assertEqual([r["type"] for r in s["rules"]],
                             ["Network","IPCIDR","Domain","DomainSuffix","Match"])
            self.assertEqual(s["rules"][3]["payload"],"blocked.test")
            self.assertEqual(s["rules"][-1]["proxy"],"Residential")
            def connect(e,domain):
                s=stack.enter_context(socket.create_connection(("127.0.0.1",e.port),3))
                s.sendall(f"CONNECT {domain}:443 HTTP/1.1\r\nHost: {domain}:443\r\n\r\n".encode())
                answer=head(s)
                if answer.startswith(b"HTTP/1.1 200"):
                    s.sendall(b"ping")
                    try:return s,s.recv(4)
                    except ConnectionResetError:return s,b""
                return s,b""
            for domain in ("exact.test","blocked.test","a.blocked.test"):
                self.assertEqual(connect(first,domain)[1],b"")
            self.assertEqual(len(requests),0)
            c,echo=connect(first,"child.exact.test");self.assertEqual(echo,b"ping")
            d,echo=connect(second,"unrelated.test");self.assertEqual(echo,b"ping")
            snap=first.snapshot()
            self.assertEqual(len(snap["connections"]),1)
            row=snap["connections"][0]
            self.assertEqual((row["host"],row["network"],row["rule"]),("child.exact.test","tcp","Match"))
            self.assertIn("Residential",row["chains"])
            self.assertTrue(row["start"])
            self.assertGreaterEqual(row["upload"],4)
            self.assertGreaterEqual(row["download"],4)
            for value in (first._secret,"synthetic-local-test","sample-only","127.0.0.1"):
                self.assertNotIn(value,str(snap))
            with self.assertRaises(mod.EngineError):second.close_connection(row["id"])
            for invalid in ("","*","../","?all","a/b",1234):
                with self.assertRaises(mod.EngineError):first.close_connection(invalid)
            self.assertTrue(first.close_connection(row["id"]))
            try:self.assertEqual(c.recv(4),b"")
            except ConnectionResetError:pass
            for _ in range(20):
                if not first.snapshot()["connections"]:break
                time.sleep(.02)
            self.assertFalse(first.snapshot()["connections"])
            d.sendall(b"test");self.assertEqual(d.recv(4),b"test")
            first.stop()
            self.assertIsNone(first._secret)
            with self.assertRaises(mod.EngineError):first.snapshot()

    def test_hy2_port_range_starts_and_sends_only_to_front(self):
        # Choose two adjacent temporary UDP ports under our exclusive test control.
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as u1, socket.socket(
                socket.AF_INET,socket.SOCK_DGRAM) as u2:
            for _ in range(20):
                with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as candidate:
                    candidate.bind(("127.0.0.1",0));first=candidate.getsockname()[1]
                if first==65535:continue
                try:u2.bind(("127.0.0.1",first+1))
                except OSError:continue
                u1.bind(("127.0.0.1",first));break
            else:self.skipTest("no two adjacent temporary UDP fixture ports")
            a=hy2_node();a["ports"]=f"{first}-{first+1}"
            e=mod.Engine(self.core,a,nodes()[1],"8.8.8.8")
            e._cfg["proxies"][0]["server"]="127.0.0.1"
            e._cfg["proxies"][1]["server"]="127.0.0.1"
            self.addCleanup(e.stop)
            port=e.start()
            with socket.create_connection(("127.0.0.1",port),3) as c:
                c.sendall(b"CONNECT offline.invalid:443 HTTP/1.1\r\nHost: offline.invalid:443\r\n\r\nping")
                socks,_,_=select.select([u1,u2],[],[],4)
                self.assertTrue(socks,"expected a QUIC initial at the dedicated front fixture")
                packet,addr=socks[0].recvfrom(65535)
                self.assertEqual(addr[0],"127.0.0.1")
                self.assertGreaterEqual(len(packet),1200)
                self.assertNotIn(b"synthetic-local-test",packet)
            e.stop()

    def test_hy2_certificate_pin_and_tcp_payload(self):
        macos = sys.platform == "darwin"
        openssl = (Path("/usr/bin/openssl") if macos else
                   Path(os.environ.get("ProgramFiles",r"C:\Program Files"))/"Git/usr/bin/openssl.exe")
        if not openssl.is_file():self.skipTest("fixture requires OpenSSL")
        output = "/dev/stdout" if macos else "-"
        # Generate an ephemeral test certificate and key on stdout. No store changes or key files.
        generated=subprocess.run([str(openssl),"req","-x509","-newkey","ec","-pkeyopt",
            "ec_paramgen_curve:prime256v1","-pkeyopt","ec_param_enc:named_curve",
            "-nodes","-keyout",output,"-out",output,
            "-subj","/CN=front.example.net","-addext","subjectAltName=DNS:front.example.net",
            "-days","1"],capture_output=True,text=True,timeout=8,check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        cert=re.search(r"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----",
                       generated.stdout,re.S)[0]+"\n"
        key=re.search(r"-----BEGIN PRIVATE KEY-----.*?-----END PRIVATE KEY-----",
                      generated.stdout,re.S)[0]+"\n"
        pin=hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert)).hexdigest()
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as reserve:
            reserve.bind(("127.0.0.1",0));hy_port=reserve.getsockname()[1]
        a=hy2_node();del a["ports"];a["port"]=hy_port
        traffic=[]
        def landing(conn):
            traffic.append(head(conn))
            conn.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            if conn.recv(4)==b"ping":conn.sendall(b"pong")
        with mock_server(landing) as land_port, scratch_home() as tmp:
            # The synthetic server can only relay to the fixture on loopback.
            cfg={"mode":"rule","log-level":"silent","allow-lan":False,
                 "listeners":[{"name":"test-in","type":"hysteria2","listen":"127.0.0.1",
                    "port":hy_port,"users":{"test":a["password"]},"alpn":["h3"],
                    "certificate":cert,"private-key":key}],
                 "rules":["IP-CIDR,127.0.0.1/32,DIRECT,no-resolve","MATCH,REJECT"]}
            job=mod._MacJob() if macos else mod._Job()
            server=subprocess.Popen([str(self.core),"-d",tmp,"-f","-"],stdin=subprocess.PIPE,
                cwd=str(self.core.parent),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                process_group=0 if macos else -1,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            try:
                job.attach(server)
                with server.stdin as stream:stream.write(json.dumps(cfg).encode())
                time.sleep(.15)
                self.assertIsNone(server.poll())
                for trusted in (True,False):
                    pre=len(traffic)
                    e=mod.Engine(self.core,{**a,"fingerprint":pin if trusted else "cf"*32},
                                 nodes()[1],"8.8.8.8")
                    e._cfg["proxies"][0]["server"]="127.0.0.1"
                    e._cfg["proxies"][1].update(server="127.0.0.1",port=land_port)
                    # Trust only this ephemeral fixture in this process, using the 1.19.33
                    # spelling. No production configuration accepts custom root certificates.
                    e._cfg["tls"]={"custom-certifactes":[cert],"custom-certificates":[cert]}
                    try:
                        port=e.start()
                        with socket.create_connection(("127.0.0.1",port),4) as c:
                            c.sendall(b"CONNECT offline.invalid:443 HTTP/1.1\r\nHost: offline.invalid:443\r\n\r\n")
                            echo=b""
                            try:
                                if head(c).startswith(b"HTTP/1.1 200"):
                                    c.sendall(b"ping");echo=c.recv(4)
                            except (ConnectionResetError,TimeoutError):pass
                            self.assertEqual(echo,b"pong" if trusted else b"")
                            self.assertEqual(len(traffic)-pre,1 if trusted else 0)
                    finally:e.stop()
            finally:
                job.close()
                if server.poll() is None:server.kill()
                server.wait(timeout=8)

    def test_tcp_chain_and_bad_land_credentials(self):
        for accepted in [True,False]:
            with self.subTest(accepted=accepted):
                front_queries=[]; landing_queries=[]
                def landing(conn):
                    req=head(conn); landing_queries.append(req)
                    if accepted:
                        conn.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
                        if conn.recv(4)==b"ping": conn.sendall(b"pong")
                    else:
                        conn.sendall(b'HTTP/1.1 407 Proxy Authentication Required\r\nContent-Length: 0\r\n\r\n')
                with mock_server(landing) as land_port:
                    def front(sock):
                        req=head(sock); front_queries.append(req)
                        exact=f"CONNECT 127.0.0.1:{land_port} ".encode()
                        if not req.startswith(exact): return
                        with socket.create_connection(("127.0.0.1",land_port),2) as target:
                            sock.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
                            for _ in range(10):
                                readable,_,_=select.select([sock,target],[],[],3)
                                if not readable: return
                                for src in readable:
                                    data=src.recv(16384)
                                    if not data: return
                                    (target if src is sock else sock).sendall(data)
                    with mock_server(front) as front_port:
                        a,b=nodes()
                        # Keep production public-endpoint checks intact, redirect only this fixture
                        # to the two in-process simulated peers. No external lookup or dial occurs.
                        e=mod.Engine(self.core,a,b,"8.8.8.8"); self.addCleanup(e.stop)
                        for node,port in zip(e._cfg["proxies"],(front_port,land_port)):
                            node.update(server="127.0.0.1",port=port)
                        port=e.start()
                        self.assertTrue(e.alive())
                        pid=e._proc.pid; home=Path(e._home.name)
                        self.assertTrue(mod._owns_listener(pid,port))
                        with socket.create_connection(("127.0.0.1",port),2) as conn:
                            # Mihomo may retry a rejected upstream CONNECT for its
                            # full 5 s TCP budget. Require an actual close/reset.
                            conn.settimeout(4 if accepted else 7)
                            conn.sendall(b"CONNECT offline.invalid:443 HTTP/1.1\r\nHost: offline.invalid:443\r\n\r\n")
                            reply=head(conn)
                            if reply.startswith(b"HTTP/1.1 200"):
                                conn.sendall(b"ping")
                                try: echo=conn.recv(4)
                                except ConnectionResetError: echo=b""
                            else:
                                echo=b""
                            self.assertEqual(echo,b"pong" if accepted else b"")
                        end=time.monotonic()+3
                        while time.monotonic()<end and not landing_queries: time.sleep(.01)
                        self.assertTrue(front_queries)
                        self.assertTrue(landing_queries)
                        self.assertTrue(landing_queries[0].startswith(b"CONNECT offline.invalid:443 "))
                        auth=base64.b64encode(b"sample-only:synthetic-local-test")
                        self.assertIn(auth,landing_queries[0])
                        self.assertNotIn(auth,front_queries[0])
                        if not accepted:
                            with self.assertRaises(mod.EngineError): e.verify()
                        for f in home.iterdir():
                            if f.is_file():
                                self.assertNotIn(b"synthetic-local-test",f.read_bytes())
                        e.stop()
                        self.assertFalse(e.alive())
                        self.assertFalse(home.exists())
                        self.assertFalse(mod._owns_listener(pid,port))

    def test_parent_abrupt_exit_kills_own_core(self):
        with tempfile.TemporaryDirectory(prefix="ClaudeNet-jobtest-") as tmp:
            code=("import sys,os,tempfile; from claude_net.engine import Engine,find_core;"
                  "tempfile.tempdir=sys.argv[1];"
                  "a={'type':'http','server':'front.example.com','port':1234};"
                  "b={'type':'http','server':'landing.example.com','port':1234};"
                  "e=Engine(find_core(),a,b,'8.8.8.8'); port=e.start();"
                  "print(e._proc.pid,port,flush=True); os._exit(0)")
            result=subprocess.run([sys.executable,"-B","-c",code,tmp],cwd=Path(__file__).resolve().parents[1],
                                  capture_output=True,text=True,timeout=10,check=True)
            pid,port=map(int,result.stdout.split())
            for _ in range(60):
                if not mod._owns_listener(pid,port):break
                time.sleep(.05)
            self.assertFalse(mod._owns_listener(pid,port))


if __name__=="__main__":
    unittest.main()
