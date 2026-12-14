import io
import os
from pathlib import Path
import socket
import ssl
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from claude_net import checks, speed


class Response:
    def __init__(self, size=0, status=200, *, reported=None, encoding="identity", mime="application/octet-stream"):
        self.status = status
        self.data = io.BytesIO(b"\x07" * size)
        self.headers = {"Content-Length": str(size if reported is None else reported),
                        "Content-Type": mime, "Content-Encoding": encoding}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def getheader(self, key, default=None):
        return self.headers.get(key, default)

    def read(self, n):
        return self.data.read(n)


class Speed(unittest.TestCase):
    def setUp(self):
        self.cancel = threading.Event()
        self.responses = [Response(), Response(speed.DOWNLOAD_BYTES), Response()]
        self.seen = []
        self.tunnels = []
        self.closed = []
        self.owners = patch.object(speed, "_owner", return_value=(99, 12.25))
        self.owner = self.owners.start()
        self.addCleanup(self.owners.stop)
        self.https = patch.object(speed.http.client, "HTTPSConnection", self.connection)
        self.https.start()
        self.addCleanup(self.https.stop)

    def connection(self, addr, port, *, timeout, context):
        self.assertEqual((addr, port), ("127.0.0.1", 34567))
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertGreaterEqual(context.minimum_version, ssl.TLSVersion.TLSv1_2)
        self.assertLessEqual(timeout, 8)
        c = SimpleNamespace(sock=None)
        c.set_tunnel = lambda host, port: self.tunnels.append((host, port))
        c.connect = lambda: None
        c.request = lambda method, path, body, headers: self.seen.append((method, path, body, headers))
        c.getresponse = lambda: self.responses.pop(0)
        c.close = lambda: self.closed.append(True)
        return c

    def test_dedicated_proxy_identity_supports_controller_too(self):
        def listen(port):
            return SimpleNamespace(pid=99, family=socket.AF_INET, status=checks.psutil.CONN_LISTEN,
                                   laddr=SimpleNamespace(port=port, ip="127.0.0.1"))
        listener = [listen(34567), listen(34568)]
        exe = Path(os.getcwd()) / "synthetic.exe"
        proc = SimpleNamespace(pid=99, ppid=os.getpid, create_time=lambda: 12.25, exe=lambda: str(exe))
        with patch.object(checks.psutil, "net_connections", return_value=listener), \
                patch.object(checks.psutil, "Process", return_value=proc), \
                patch.object(checks.engine, "find_core", return_value=exe), \
                patch.object(checks.engine, "_owns_listener", return_value=True):
            self.assertEqual(checks._owner(34567), (99, 12.25))
            proc.ppid = lambda: os.getpid() + 1
            with self.assertRaises(ValueError):
                checks._owner(34567)

    def test_budget_timing_and_strict_tunnels(self):
        with patch.object(speed.time, "perf_counter", side_effect=[1, 1.1, 2, 2.1, 4, 5, 6]):
            out = speed.measure(34567, self.cancel)
        self.assertEqual(out, {"latency_ms": 100.0, "download_mbps": 20.972, "upload_mbps": 8.389})
        self.assertEqual(self.tunnels, [(speed.HOST, 443)] * 3)
        self.assertEqual(len(self.closed), 3)
        self.assertEqual(self.seen[0][:3], ("GET", "/backend/empty.php", None))
        self.assertEqual(self.seen[1][:3], ("GET", "/backend/garbage.php?ckSize=5", None))
        self.assertEqual(self.seen[2][:2], ("POST", "/backend/empty.php"))
        self.assertEqual(len(self.seen[2][2]), 1024 * 1024)
        self.assertEqual(self.seen[2][3]["Content-Type"], "application/octet-stream")
        self.assertEqual(self.seen[2][3]["Content-Length"], str(1024 * 1024))
        self.assertEqual(speed.DOWNLOAD_BYTES, 5 * 1024 * 1024)
        self.assertNotIn("Authorization", self.seen[2][3])

    def test_fail_closed_without_owned_port_or_after_pid_change(self):
        self.owner.side_effect = OSError()
        self.assertEqual(set(speed.measure(34567, self.cancel).values()), {None})
        self.assertFalse(self.tunnels)
        self.owner.side_effect = [(1, 5), (1, 5), (1, 9), (1, 9), (1, 9)]
        self.assertEqual(set(speed.measure(34567, self.cancel).values()), {None})
        self.assertEqual(len(self.tunnels), 1)
        self.assertFalse(self.seen)

    def test_cancel_before_or_during(self):
        self.cancel.set()
        self.assertEqual(set(speed.measure(34567, self.cancel).values()), {None})
        self.assertEqual(self.seen, [])
        self.cancel.clear()
        def finish(*args):
            self.cancel.set()
            return 10.0
        with patch.object(speed, "_sample", side_effect=finish) as measure:
            speed.measure(34567, self.cancel)
        self.assertEqual(measure.call_count, 1)

    def test_failed_download_preserves_other_measurements(self):
        self.responses[1] = Response(13, reported=speed.DOWNLOAD_BYTES)
        got = speed.measure(34567, self.cancel)
        self.assertIsNone(got["download_mbps"])
        self.assertIsNotNone(got["latency_ms"])
        self.assertIsNotNone(got["upload_mbps"])

    def test_redirects_html_compression_and_oversized_payloads_rejected(self):
        self.responses = [Response(status=302), Response(3, reported=9_000_000), Response(42, mime="text/html")]
        self.assertEqual(set(speed.measure(34567, self.cancel).values()), {None})
        self.assertEqual(len(self.tunnels), 3)
        for bad in [Response(1, encoding="gzip"), Response(1, mime="text/html")]:
            with self.assertRaises(ValueError):
                speed._read_body(bad, 1, self.cancel, float("inf"))
        with self.assertRaises(TimeoutError):
            speed._read_body(Response(1), 1, self.cancel, 0)


if __name__ == "__main__":
    unittest.main()
