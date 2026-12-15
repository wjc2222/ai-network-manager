"""Exercise the direct transport with synthetic DNS, sockets and TLS responses."""
from io import BytesIO
import socket
import ssl
import unittest
from unittest.mock import MagicMock, patch

from claude_net import store


URL = "https://provider.example.org:8443/list?token=synthetic"
V6 = "2606:4700:4700::1111"


def answer(ip):
    family = socket.AF_INET6 if ":" in ip else socket.AF_INET
    return family, socket.SOCK_STREAM, 6, "", (ip, 8443)


class DirectDownload(unittest.TestCase):
    def setUp(self):
        self.proxy = self.enterContext(patch.object(store, "_proxy_address", side_effect=ValueError))
        self.tunnel = self.enterContext(patch.object(socket, "create_connection", side_effect=AssertionError))
        self.lookup = self.enterContext(patch.object(socket, "getaddrinfo", return_value=[answer("8.8.8.8")]))
        self.factory = self.enterContext(patch.object(socket, "socket"))
        self.raw = self.factory.return_value
        self.wrap = self.enterContext(patch.object(ssl.SSLContext, "wrap_socket", autospec=True))
        self.tls = self.wrap.return_value
        self.tls.makefile.return_value = BytesIO(
            b"HTTP/1.1 200 OK\r\nContent-Length: 4\r\n"
            b"Subscription-Userinfo: upload=2;download=4;total=12;expire=1900000000;token=hidden\r\n\r\nyaml")

    def test_pins_one_resolution_and_verifies_original_host(self):
        self.lookup.side_effect = [[answer("8.8.8.8"), answer(V6)], [answer("127.0.0.1")]]
        metadata = {}
        self.assertEqual(store.fetch_subscription(URL, metadata=metadata, direct=True), b"yaml")
        self.lookup.assert_called_once_with("provider.example.org", 8443, type=socket.SOCK_STREAM)
        self.factory.assert_called_once_with(socket.AF_INET, socket.SOCK_STREAM)
        self.raw.connect.assert_called_once_with(("8.8.8.8", 8443))
        self.raw.sendall.assert_not_called()
        self.proxy.assert_not_called()
        ctx, sock = self.wrap.call_args.args
        self.assertIs(sock, self.raw)
        self.assertTrue(ctx.check_hostname)
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        self.assertEqual(self.wrap.call_args.kwargs["server_hostname"], "provider.example.org")
        self.tls.do_handshake.assert_called_once_with()
        request = self.tls.sendall.call_args.args[0]
        self.assertIn(b"GET /list?token=synthetic HTTP/1.1\r\n", request)
        self.assertIn(b"Host: provider.example.org:8443\r\n", request)
        self.assertEqual(metadata, {"used_bytes": 6, "total_bytes": 12, "expiry": 1900000000})
        with self.assertRaises(ValueError):
            store.fetch_subscription(URL)
        self.proxy.assert_called_once_with(None)
        self.lookup.assert_called_once()

    def test_ipv6_literal_needs_no_dns(self):
        store.fetch_subscription(f"https://[{V6}]/", direct=True)
        self.lookup.assert_not_called()
        self.factory.assert_called_once_with(socket.AF_INET6, socket.SOCK_STREAM)
        self.raw.connect.assert_called_once_with((V6, 443))
        self.assertEqual(self.wrap.call_args.kwargs["server_hostname"], V6)
        self.assertIn(f"Host: [{V6}]:443\r\n".encode(), self.tls.sendall.call_args.args[0])

    def test_dual_stack_retry_only_before_tls_on_already_checked_answers(self):
        self.lookup.return_value = [answer(V6), answer(V6), answer("8.8.8.8")]
        v6 = MagicMock()
        v6.connect.side_effect = TimeoutError
        self.factory.side_effect = [v6, self.raw]
        self.assertEqual(store.fetch_subscription(URL, direct=True), b"yaml")
        v6.connect.assert_called_once_with((V6, 8443))
        v6.close.assert_called_once()
        self.raw.connect.assert_called_once_with(("8.8.8.8", 8443))
        self.lookup.assert_called_once()
        self.tls.sendall.assert_called_once()
        self.proxy.assert_not_called()

    def test_only_explicit_boolean_without_proxy_can_go_direct(self):
        for direct, proxy in ((1, None), ("true", None), (True, ""), (True, "http://127.0.0.1:7890")):
            with self.subTest(direct=direct, proxy=proxy), self.assertRaises(ValueError):
                store.fetch_subscription(URL, proxy, direct=direct)
        self.proxy.assert_not_called()
        self.lookup.assert_not_called()
        self.factory.assert_not_called()

    def test_reject_unsafe_urls_before_dns(self):
        for host in ("127.1", "0177.0.0.1", "0x7f000001", "2130706433", "10.1.2.3",
                     "[::1]", "[::ffff:127.0.0.1]", f"[{V6}]other.org", "user:pw@example.org"):
            with self.subTest(host=host), self.assertRaises(ValueError):
                store.fetch_subscription(f"https://{host}/", direct=True)
        with self.assertRaises(ValueError):
            store.fetch_subscription("http://provider.example.org/", direct=True)
        self.lookup.assert_not_called()
        self.factory.assert_not_called()

    def test_reject_empty_or_mixed_dns_results_before_connect(self):
        for addresses in ([], [V6, "192.168.1.1"], ["8.8.8.8", "fc00::1"], ["169.254.169.254"]):
            with self.subTest(addresses=addresses), self.assertRaises(ValueError):
                self.lookup.return_value = [answer(ip) for ip in addresses]
                store.fetch_subscription(URL, direct=True)
        self.factory.assert_not_called()
        self.proxy.assert_not_called()

    def test_dns_timeout_cannot_start_a_late_connection(self):
        with (patch.object(store.threading, "Thread") as thread,
              patch.object(store.time, "monotonic", side_effect=[0, 2]), self.assertRaises(ValueError)):
            store.fetch_subscription(URL, direct=True)
        thread.return_value.join.assert_called_once_with(18)
        thread.call_args.kwargs["target"]()
        self.lookup.assert_called_once()
        self.factory.assert_not_called()

    def test_bad_certificate_never_sends_token_or_retries(self):
        self.lookup.return_value = [answer("8.8.8.8"), answer(V6)]
        self.tls.do_handshake.side_effect = ssl.SSLCertVerificationError(URL)
        with self.assertRaises(ValueError) as failed:
            store.fetch_subscription(URL, direct=True)
        self.assertNotIn("synthetic", str(failed.exception))
        self.tls.sendall.assert_not_called()
        self.raw.connect.assert_called_once()
        self.raw.close.assert_called_once()
        self.proxy.assert_not_called()

    def test_redirect_compression_oversize_and_truncation_are_rejected(self):
        for headers in (b"302 Found\r\nLocation: https://other.example.org",
                        b"200 OK\r\nContent-Encoding: gzip",
                        b"200 OK\r\nContent-Length: 3145729",
                        b"200 OK\r\nContent-Length: 10"):
            self.tls.makefile.return_value = BytesIO(b"HTTP/1.1 " + headers + b"\r\n\r\nyaml")
            metadata = {"expiry": 1900000000, "total_bytes": 12}
            with self.subTest(headers=headers), self.assertRaises(ValueError):
                store.fetch_subscription(URL, direct=True, metadata=metadata)
            self.assertEqual(metadata, {})
        self.assertEqual(self.raw.connect.call_count, 4)
        self.proxy.assert_not_called()
