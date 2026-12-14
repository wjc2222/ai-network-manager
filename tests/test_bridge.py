"""Loopback-only regression tests for the browser relay and its session lease."""
import json
import queue
import select
import socket
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from claude_net import bridge, engine
from claude_net.desktop import DesktopError
from claude_net.session import Session


def read_head(sock):
    # Do not consume any tunnel bytes that follow the CONNECT response.
    data = bytearray()
    while not data.endswith(b"\r\n\r\n"):
        byte = sock.recv(1)
        if not byte or len(data) >= 16384:
            raise AssertionError("Incomplete or oversized handshake")
        data.extend(byte)
    return bytes(data)


def read_exact(sock, size):
    data = bytearray()
    while len(data) < size:
        part = sock.recv(size - len(data))
        if not part:
            raise AssertionError("Unexpected tunnel EOF")
        data.extend(part)
    return bytes(data)


class BrowserRelay(unittest.TestCase):
    def setUp(self):
        self.upstream = self.enterContext(socket.socket())
        self.upstream.bind(("127.0.0.1", 0))
        self.upstream.listen()
        self.upstream.settimeout(2)
        self.addr = self.upstream.getsockname()
        self.relay = bridge.BrowserBridge(0)
        self.addCleanup(self.relay.close)
        self.assertEqual(self.relay.server_address[0], "127.0.0.1")
        self.host = "127.0.0.1:%d" % self.relay.server_address[1]
        self.core = SimpleNamespace(port=self.addr[1], alive=Mock(return_value=True),
                                    start=Mock(), stop=Mock(), verify=Mock())
        self.baseline = self.enterContext(patch.object(bridge, "baseline",
            return_value={"mode": "system", "proxy": "DIRECT", "bypass": []}))
        # Even a regression must not resolve public hosts or dial the real network.
        self.dials = []
        self.blocked = []
        connect = socket.socket.connect

        def guard(sock, address):
            if address != self.relay.server_address:
                self.dials.append(address)
            if address not in (self.relay.server_address, self.addr):
                self.blocked.append(address)
                raise OSError("unexpected dial")
            return connect(sock, address)

        def resolve(host, port, *_args, **_kwargs):
            if (host, port) != self.addr:
                self.blocked.append((host, port))
                raise socket.gaierror("unexpected DNS or port")
            return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", self.addr)]

        self.enterContext(patch.object(socket.socket, "connect", guard))
        self.enterContext(patch.object(socket, "getaddrinfo", resolve))
        self.addCleanup(self.assertEqual, self.blocked, [])

    def request(self, packet):
        client = self.enterContext(socket.socket())
        client.settimeout(2)
        client.connect(self.relay.server_address)
        client.sendall(packet)
        return client

    def connect(self, target="claude.ai:443", extra=b"", tail=b""):
        return self.request(f"CONNECT {target} HTTP/1.1\r\n".encode() + extra + b"\r\n" + tail)

    def accept(self):
        peer, _ = self.upstream.accept()
        self.enterContext(peer)
        peer.settimeout(2)
        return peer, read_head(peer)

    def tunnel(self, target="claude.ai:443"):
        client = self.connect(target)
        peer, _ = self.accept()
        peer.sendall(b"HTTP/1.1 200 OK\r\n\r\n")
        self.assertIn(b" 200 ", read_head(client))
        return client, peer

    def assert_closed(self, sock):
        try:
            self.assertEqual(sock.recv(1), b"")
        except (ConnectionAbortedError, ConnectionResetError):
            pass  # Both are possible when shutdown races a Windows socket read.

    def status_request(self, *, method="GET", origin=bridge.ORIGIN, host=None,
                       header="X-AI-Manager: 1\r\n"):
        origin_header = "" if origin is None else f"Origin: {origin}\r\n"
        packet = (f"{method} /status HTTP/1.1\r\nHost: {host or self.host}\r\n"
                  f"{origin_header}{header}\r\n")
        client = self.request(packet.encode())
        with client.makefile("rb") as stream:
            return stream.read()

    def status(self):
        head, body = self.status_request().split(b"\r\n\r\n", 1)
        self.assertIn(b" 200 ", head)
        self.assertIn(b"Cache-Control: no-store", head)
        self.assertIn(f"Access-Control-Allow-Origin: {bridge.ORIGIN}".encode(), head)
        return json.loads(body)

    def test_connect_rebuilds_headers_and_relays_early_and_live_bytes(self):
        self.relay.grant(self.core)
        client = self.connect("API.Anthropic.com.:443",
            b"Host: other.invalid\r\nProxy-Authorization: Basic fixture\r\n"
            b"Authorization: Bearer fixture\r\nCookie: id=fixture\r\n", b"early-client")
        peer, packet = self.accept()
        self.assertEqual(packet, b"CONNECT api.anthropic.com:443 HTTP/1.1\r\n"
                                 b"Host: api.anthropic.com:443\r\n\r\n")
        self.assertFalse(self.status()["seen"]["claude"])
        peer.sendall(b"HTTP/1.1 200 OK\r\nSet-Cookie: fixture\r\n\r\nearly-peer")
        self.assertEqual(read_head(client), b"HTTP/1.1 200 Connection Established\r\n\r\n")
        self.assertEqual(read_exact(client, 10), b"early-peer")
        self.assertEqual(read_exact(peer, 12), b"early-client")
        client.sendall(b"\x00\xff")
        self.assertEqual(read_exact(peer, 2), b"\x00\xff")
        peer.sendall(b"\xff\x00")
        self.assertEqual(read_exact(client, 2), b"\xff\x00")
        self.assertEqual(self.status()["seen"], {"claude": True, "gemini": False})
        self.assertEqual(self.dials, [self.addr])

    def test_forbidden_destinations_cannot_reach_upstream(self):
        self.relay.grant(self.core)
        for target in ("other.invalid:443", "claude.ai.evil.invalid:443", "fakeclaude.ai:443",
                       "gemini.google.com.evil.invalid:443", "accounts.google.com:443",
                       "127.0.0.1:443", "[::1]:443", "claude.ai:80", "foo@claude.ai:443"):
            with self.subTest(target=target):
                self.assertIn(b" 403 ", read_head(self.connect(target)))
        self.assertEqual(self.dials, [])

    def test_ungranted_dead_and_revoked_routes_fail_closed(self):
        self.assertIn(b" 503 ", read_head(self.connect()))
        self.relay.grant(self.core)
        self.core.alive.return_value = False
        self.assertIn(b" 503 ", read_head(self.connect()))
        self.assertFalse(self.status()["online"])
        self.relay.revoke()
        self.core.alive.return_value = True
        self.assertIn(b" 503 ", read_head(self.connect()))
        self.assertEqual(self.dials, [])

    def test_upstream_denial_never_falls_back_or_marks_seen(self):
        self.relay.grant(self.core)
        for code in (403, 407, 503):
            with self.subTest(code=code):
                client = self.connect("gemini.google.com:443")
                peer, _ = self.accept()
                peer.sendall(f"HTTP/1.1 {code} Denied\r\nProxy-Authenticate: fixture\r\n\r\n".encode())
                self.assertEqual(read_head(client), b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
                self.assert_closed(client)
        self.assertEqual(self.dials, [self.addr] * 3)
        self.assertFalse(self.status()["seen"]["gemini"])

    def test_revoke_cuts_established_and_pending_tunnels_and_resets_epoch(self):
        self.relay.grant(self.core)
        client, peer = self.tunnel("gemini.google.com:443")
        pending = self.connect()
        waiting, _ = self.accept()
        before = self.status()
        self.assertTrue(before["epoch"])
        self.assertEqual(before["seen"], {"claude": False, "gemini": True})
        self.relay.revoke()
        for sock in (client, peer, pending, waiting):
            self.assert_closed(sock)
        self.assertEqual(self.status()["epoch"], "")
        self.relay.grant(self.core)
        after = self.status()
        self.assertNotEqual(after["epoch"], before["epoch"])
        self.assertEqual(after["seen"], {"claude": False, "gemini": False})

    def preconnect(self):
        # Synchronize with the worker starting its read, not the TCP backlog.
        admitted = threading.Event()
        original = bridge._head

        def on_read(sock):
            admitted.set()
            return original(sock)

        with patch.object(bridge, "_head", on_read):
            client = self.request(b"CONNECT claude.ai:443 HTTP/1.1\r\n")
            self.assertTrue(admitted.wait(2), "Worker did not accept the preconnection")
        return client

    def test_revoke_closes_preconnection_before_connect_headers_are_complete(self):
        self.relay.grant(self.core)
        client = self.preconnect()
        self.relay.revoke()
        self.relay.grant(self.core)
        self.assert_closed(client)
        self.assertEqual(self.dials, [])

    def test_offline_preconnection_cannot_use_a_later_grant(self):
        client = self.preconnect()
        self.relay.grant(self.core)
        try:
            client.sendall(b"\r\n")
            ready, _, _ = select.select([client, self.upstream], [], [], 2)
            self.assertNotIn(self.upstream, ready, "Old preconnection reached the new upstream")
            self.assertIn(client, ready, "Stale preconnection was left open")
            with client.makefile("rb") as stream:
                response = stream.read()
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
            response = b""
        self.assertTrue(not response or b" 503 " in response)
        self.assertEqual(self.dials, [])
        self.assertFalse(self.status()["seen"]["claude"])

    def test_status_checks_origin_host_and_custom_header_before_reading_settings(self):
        self.relay.grant(self.core)
        for params in ({"origin": "https://evil.invalid"}, {"origin": bridge.ORIGIN + "x"},
                       {"origin": "null"}, {"origin": ""}, {"host": "other.invalid"},
                       {"origin": bridge.ORIGIN + "\r\noRigin: https://evil.invalid"},
                       {"header": ""}, {"header": "X-AI-Manager: 0\r\n"},
                       {"origin": None, "header": ""},
                       {"method": "OPTIONS", "origin": "https://evil.invalid"}):
            with self.subTest(params=params):
                response = self.status_request(**params)
                self.assertNotIn(b" 200 ", response)
                self.assertNotIn(b"Access-Control-Allow-Origin", response)
                self.assertNotIn(b"epoch", response)
        self.baseline.assert_not_called()
        preflight = self.status_request(method="OPTIONS", header="")
        self.assertIn(b" 204 ", preflight)
        self.assertIn(f"Access-Control-Allow-Origin: {bridge.ORIGIN}".encode(), preflight)
        self.assertTrue(self.status()["online"])
        # A privileged extension GET may omit Origin, but still needs X-AI-Manager.
        self.assertIn(b" 200 ", self.status_request(origin=None))
        self.assertEqual(self.dials, [])

    def test_occupied_port_dead_core_loop_and_duplicate_grants_are_rejected(self):
        with self.assertRaises(OSError):
            duplicate = bridge.BrowserBridge(self.relay.server_address[1])
            self.addCleanup(duplicate.close)
        self.core.alive.return_value = False
        with self.assertRaises(ValueError):
            self.relay.grant(self.core)
        self.core.alive.return_value = True
        with self.assertRaises(ValueError):
            self.relay.grant(SimpleNamespace(port=self.relay.server_address[1], alive=lambda: True))
        self.relay.grant(self.core)
        with self.assertRaises(ValueError):
            self.relay.grant(self.core)

    def start_session(self):
        self.events = queue.Queue()
        account = {"residential": {}, "expected": "192.0.2.7"}
        self.evidence = {"ip": account["expected"], "probes": ["one", "two"]}
        self.core.verify.return_value = self.evidence
        apps = SimpleNamespace(DesktopError=DesktopError, ensure_stopped=Mock())
        self.session = Session(lambda kind, data: self.events.put(kind), apps=apps,
                               locate=lambda: "fixture", core=Mock(return_value=self.core))
        self.addCleanup(self.finish_session)
        with self.assertRaises(ValueError):
            self.session.share_browser(self.relay, self.core.port)
        self.session.start(account, {"nodes": [{"name": "fixture", "port": self.core.port}]})
        self.wait_event("verified")
        with self.assertRaises(ValueError):
            self.session.share_browser(self.relay, self.relay.server_address[1])
        self.session.share_browser(self.relay, self.core.port)
        self.assertTrue(self.status()["online"])

    def finish_session(self):
        self.session.stop()
        if self.session.thread is not None:
            self.session.thread.join(3)
        self.assertFalse(self.session.active)

    def wait_event(self, expected):
        while True:
            kind = self.events.get(timeout=3)
            if kind == expected:
                return
            self.assertNotIn(kind, ("ended", "failed", "stop_failed"))

    def test_session_stop_withdraws_immediately_and_prevents_regrant(self):
        self.start_session()
        client, peer = self.tunnel()
        self.session.stop()
        self.assertIsNone(self.relay.core)
        self.assert_closed(client)
        self.assert_closed(peer)
        self.assertIn(b" 503 ", read_head(self.connect()))
        with self.assertRaises(ValueError):
            self.session.share_browser(self.relay, self.core.port)
        self.wait_event("ended")
        self.core.stop.assert_called_once()

    def test_second_relay_cannot_orphan_first_but_same_relay_can_be_reauthorized(self):
        self.start_session()
        other = bridge.BrowserBridge(0)
        self.addCleanup(other.close)
        with self.assertRaises(ValueError):
            self.session.share_browser(other, self.core.port)
        self.assertIsNone(other.core)
        before = self.status()["epoch"]
        self.relay.revoke()
        self.session.share_browser(self.relay, self.core.port)
        self.assertNotEqual(self.status()["epoch"], before)
        self.session.stop()
        self.assertIsNone(self.relay.core)

    def test_exit_mismatch_revokes_and_disconnects(self):
        self.start_session()
        client, peer = self.tunnel()
        self.core.verify.side_effect = engine.ExitMismatch("192.0.2.8")
        self.session.request("check")
        self.wait_event("failed")
        self.wait_event("ended")
        self.assert_closed(client)
        self.assert_closed(peer)
        self.assertFalse(self.status()["online"])
        self.assertIn(b" 503 ", read_head(self.connect()))

    def test_recovery_even_on_same_port_requires_fresh_consent(self):
        self.start_session()
        old_epoch = self.status()["epoch"]
        client, peer = self.tunnel()
        self.core.verify.side_effect = [engine.EngineError("fixture"), self.evidence]
        self.session.request("verify")
        self.wait_event("lost")
        self.wait_event("verified")
        self.assert_closed(client)
        self.assert_closed(peer)
        self.assertFalse(self.status()["online"])
        self.assertIn(b" 503 ", read_head(self.connect()))
        self.session.share_browser(self.relay, self.core.port)
        self.assertNotEqual(self.status()["epoch"], old_epoch)


if __name__ == "__main__":
    unittest.main()
