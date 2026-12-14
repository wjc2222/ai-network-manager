"""All fixtures are synthetic; no external services, subscriptions or accounts are used."""
import json
import os
from pathlib import Path
import socketserver
import tempfile
import threading
import unittest
from unittest.mock import patch

import yaml

from claude_net import store as s


def node(**opts):
    return dict({"name": "示例前置", "type": "http", "server": "edge.example.org",
                 "port": 443, "username": "test-only", "password": "synthetic-only",
                 "tls": True}, **opts)


def doc(*nodes, **top):
    return yaml.safe_dump(dict(top, proxies=list(nodes)), allow_unicode=True).encode()


class ImportTest(unittest.TestCase):
    def test_hy2_options_and_fingerprint_are_preserved(self):
        n = dict(name="HY2", type="hysteria2", server="edge.example.org", port=443,
                 ports="30000-34000", password="fake", sni="edge.example.org", up=70,
                 down="20 Mbps", alpn=["h3"], fingerprint=":".join(["ab"] * 32),
                 **{"skip-cert-verify": False, "hop-interval": 30, "obfs": "salamander",
                    "obfs-password": "fake"})
        imported, skips = s.parse_subscription_report(doc(n))
        self.assertEqual(imported, [dict(n, fingerprint="ab" * 32, down=20)])
        self.assertEqual(skips, {})

    def test_no_hy2_cert_or_endpoint_bypasses(self):
        base = dict(name="HY2", type="hysteria2", server="edge.example.org", port=443,
                    password="fake")
        for extras in ({"skip-cert-verify":True}, {"tls":False}, {"fingerprint":"xy"},
                       {"server":"::1"}, {"ports":"1-65535"}, {"ports":"90-89"},
                       {"ports":"443,8443"}, {"ports":"3000-3001","hop-interval":1},
                       {"hop-interval":10}, {"alpn":["http/1.1"]}, {"up":100001},
                       {"obfs":"salamander"}, {"obfs-password":"bad"},
                       {"realm-opts":{"enable":True, "server-url":"https://example.org"}},
                       {"certificate":"C:/fake"}, {"name-cert-verify":"other.example.org"}):
            with self.subTest(extras=extras):
                nodes, info = s.parse_subscription_report(doc(dict(base, **extras)))
                self.assertEqual(nodes, [])
                self.assertEqual(sum(info.values()), 1)

    def test_safe_aggregate_all_skips_and_unique_counts(self):
        raw = doc(node(name="one"), node(name="ONE"), node(name="ONE"),
                  node(name="never log this", **{"ech-opts":{"enable":True}}),
                  node(**{"skip-cert-verify":True}), node(type="unknown"),
                  node(server="127.0.0.1"), node(name="okay"))
        good, counts = s.parse_subscription_report(raw)
        self.assertEqual(len(good), 1)
        self.assertEqual(len(good) + sum(counts.values()), 8)
        self.assertEqual(counts["名称重复"], 3)
        self.assertEqual(counts["暂不支持 ECH"], 1)
        self.assertNotIn("never log", str(counts))
        self.assertNotIn("127.0", str(counts))
        self.assertNotIn("synthetic", str(counts))
        bad = doc(node(type="direct"))
        self.assertEqual(s.parse_subscription_report(bad), ([], {"协议不受支持":1}))
        with self.assertRaises(ValueError):
            s.parse_subscription(bad)

    def test_extract_only_nodes_and_ignore_top_level_configuration(self):
        imported = s.parse_subscription(doc(node(), tun={"enable": True},
            rules=["MATCH,DIRECT"], script="not executable", **{"external-controller": "0.0.0.0:9090"}))
        self.assertEqual(imported, [node()])

    def test_protocol_matrix(self):
        uid = "11111111-1111-4111-8111-111111111111"
        rows = [node(name="one"), node(name="two", type="socks5"),
                dict(name="three", type="ss", server="edge.example.org", port=9443,
                     cipher="aes-128-gcm", password="fake"),
                dict(name="four", type="trojan", server="edge.example.org", port=9443, password="fake"),
                dict(name="five", type="vless", server="edge.example.org", port=443, uuid=uid,
                     tls=True, network="ws", **{"ws-opts": {"path": "/ws", "headers": {"Host": "edge.example.org"}}}),
                dict(name="six", type="vmess", server="edge.example.org", port=9443, uuid=uid)]
        nodes = s.parse_subscription(doc(*rows))
        self.assertEqual(len(nodes), 6)
        self.assertEqual(nodes[4]["ws-opts"], rows[4]["ws-opts"])

    def test_reject_internal_endpoints_and_noncanonical_ip(self):
        hosts = ["127.1", "127.0.0.1", "127.0.0.1.", "0x7f.0x0.0x0.0x1", "2130706433",
                 "localhost", "node.local", "foo.home.arpa", "192.168.1.4", "::1", "224.1.1.1",
                 "[::1]", "::ffff:127.0.0.1", "169.254.169.254", "100.64.1.2", "fd00::1"]
        for name in hosts:
            with self.subTest(name=name), self.assertRaises(ValueError):
                s.parse_subscription(doc(node(server=name)))

    def test_reject_unsafe_node_options(self):
        for opt in ({"dialer-proxy": "DIRECT"}, {"ca": "C:/secrets"},
                    {"skip-cert-verify": True}, {"plugin": "arbitrary"}, {"port": 0},
                    {"name": "REJECT"}, {"username": "foo\r\nX-Test: leak"}):
            with self.subTest(opt=opt):
                self.assertEqual(s.parse_subscription(doc(node(**opt), node(name="good"))), [node(name="good")])

    def test_dangerous_nested_options(self):
        n = dict(type="trojan", name="bad", server="edge.example.org", port=443,
                 password="fake", network="ws")
        for opts in ({"headers": {"Proxy-Authorization": "no"}}, {"certificate": "C:/x"},
                     {"path": "//evil.invalid/path"}, {"headers": {"Host": "127.0.0.1"}}):
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                s.parse_subscription(doc(dict(n, **{"ws-opts": opts})))

    def test_ambiguous_names_do_not_bind(self):
        self.assertEqual(s.parse_subscription(doc(node(name="A"), node(name="Ａ"),
            node(name="stays"))), [node(name="stays")])

    def test_unknown_protocol_is_never_imported_as_direct(self):
        with self.assertRaises(ValueError):
            s.parse_subscription(doc(node(type="direct")))

    def test_neutral_exporter_placeholders_only(self):
        plain = dict(name="test", type="vless", uuid="11111111-1111-4111-8111-111111111111",
                     server="edge.example.org", port=443, network="ws")
        padded = dict(plain, alterId=0, cipher="auto", encryption="none", flow=None)
        self.assertEqual(s.parse_subscription(doc(padded)), [plain])
        for change in ({"encryption":"unknown-mode"}, {"alterId":25}, {"cipher":"aes-128-gcm"},
                       {"ech-opts":{"enable":True, "query-server-name":"ech.example.org"}}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                s.parse_subscription(doc(dict(padded, **change)))

    def test_yaml_limits_duplicates_and_tags(self):
        for raw in (b"", b"\xff", doc(node()) + b"\n---\nproxies: []",
                    b"proxies: []\nproxies: []", b"proxies: &a [*a]",
                    b"proxies: [!!python/object/apply:os.system ['nonexistent']]",
                    b"proxies: [" + (b"[" * 35) + b"1" + (b"]" * 35) + b"]",
                    b"x: &a fake\nproxies: [" + (b"*a," * 1030) + b"]",
                    b"x" * (s.MAX_SUBSCRIPTION + 1)):
            with self.subTest(length=len(raw)), self.assertRaises(ValueError):
                s.parse_subscription(raw)

    def test_errors_do_not_echo_sensitive_values(self):
        with self.assertRaises(ValueError) as ex:
            s.parse_subscription(b"private-example-token: [")
        self.assertNotIn("private-example-token", str(ex.exception))


@unittest.skipUnless(os.name == "nt", "Windows DPAPI is required")
class LocalStoreTest(unittest.TestCase):
    def test_roundtrip_real_user_dpapi(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "local-store"
            st = s.Store(path)
            self.assertEqual(st.load(), {})
            data = {"nodes": [node()], "url": "https://provider.example.org/synthetic-secret-token"}
            st.save(data)
            self.assertEqual(st.load(), data)
            self.assertNotIn(b"synthetic", path.read_bytes())
            self.assertEqual(list(Path(d).iterdir()), [path])

    def test_rejected_login_password_preserves_previous_version(self):
        with tempfile.TemporaryDirectory() as d:
            st = s.Store(Path(d) / "s")
            st.save({"accounts": [{"label": "test"}]})
            old = st.path.read_bytes()
            for k in ("password", "claude_password", "refreshToken", "sessionKey"):
                with self.subTest(k=k), self.assertRaises(ValueError):
                    st.save({"accounts": [{"label": "test", k: "never written"}]})
            self.assertEqual(st.path.read_bytes(), old)

    def test_failed_atomic_replace_keeps_previous_and_cleans_tmp(self):
        with tempfile.TemporaryDirectory() as d:
            st = s.Store(Path(d) / "s")
            st.save({"accounts": [1]})
            with patch.object(s.os, "replace", side_effect=PermissionError), self.assertRaises(PermissionError):
                st.save({"accounts": [2]})
            self.assertEqual(st.load(), {"accounts": [1]})
            self.assertEqual(list(Path(d).iterdir()), [st.path])

    def test_invalid_and_corrupt_encrypted_stores_are_preserved(self):
        with tempfile.TemporaryDirectory() as d:
            st = s.Store(Path(d) / "s")
            st.save({"v": 2})
            blob = st.path.read_bytes()
            for bad in (b"not a vault", blob[:len(blob)//2]):
                st.path.write_bytes(bad)
                with self.assertRaises((ValueError, OSError)):
                    st.load()
                self.assertEqual(st.path.read_bytes(), bad)


class DownloadTest(unittest.TestCase):
    proxy = "http://127.0.0.1:7890"

    def test_invalid_subscription_urls_blocked_before_io(self):
        for u in ("http://provider.example.org/a", "https://user:secret@provider.example.org/a",
                  "https://127.0.0.1/download", "https://node.lan/download", "file:///C:/x",
                  "https://provider.example.org/a#secret", "https://127.0.0.1.nip.io/x\n"):
            with self.subTest(u=u), patch.object(s, "_https_get") as req, self.assertRaises(ValueError):
                try:
                    s.fetch_subscription(u, self.proxy)
                finally:
                    req.assert_not_called()

    def test_proxy_must_be_explicit_http_loopback(self):
        for p in ("http://8.8.8.8:82", "http://user:secret@127.0.0.1:82",
                  "socks5://127.0.0.1:82", "http://127.0.0.1", "http://127.0.0.1:80/path"):
            with self.subTest(p=p), self.assertRaises(ValueError):
                s.fetch_subscription("https://provider.example.org/fake", p)

    def test_download_pins_public_address_and_preserves_tls_identity(self):
        canned = json.dumps({"Status": 0, "Answer": [{"type": 1, "data": "8.8.8.8"}]}).encode()
        expected = doc(node())
        with patch.object(s, "_https_get", side_effect=[canned, expected]) as req:
            self.assertEqual(s.fetch_subscription("https://provider.example.org/s?test=secret", self.proxy), expected)
        doh, download = [c.args for c in req.call_args_list]
        self.assertEqual(doh[0], download[0])
        self.assertNotIn("secret", doh[4])
        self.assertEqual(download[1:5], ("8.8.8.8", "provider.example.org", 443, "/s?test=secret"))

    def test_private_doh_answer_rejected(self):
        with patch.object(s, "_https_get", return_value=b'{"Status":0,"Answer":[{"type":1,"data":"10.0.0.1"}]}') as req:
            with self.assertRaises(ValueError):
                s.fetch_subscription("https://provider.example.org/?token=secret", self.proxy)
            self.assertEqual(req.call_count, 1)

    def test_denied_local_connect_is_not_retried_direct(self):
        seen = []
        class Reject(socketserver.StreamRequestHandler):
            def handle(self):
                seen.append(self.rfile.readline())
                while self.rfile.readline().strip():
                    pass
                self.wfile.write(b"HTTP/1.1 407 Proxy Authentication Required\r\nContent-Length: 0\r\n\r\n")
        with socketserver.TCPServer(("127.0.0.1", 0), Reject) as srv:
            thread = threading.Thread(target=srv.handle_request, daemon=True)
            thread.start()
            with self.assertRaises(ValueError) as ex:
                s.fetch_subscription("https://8.8.8.8/?token=synthetic", "http://127.0.0.1:%s" % srv.server_address[1])
            thread.join(timeout=3)
        self.assertEqual(seen, [b"CONNECT 8.8.8.8:443 HTTP/1.1\r\n"])
        self.assertNotIn("synthetic", str(ex.exception))


if __name__ == "__main__":
    unittest.main()
