"""Isolated WebEngine smoke test with synthetic pages served on loopback only."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


_PROBE = r"""
import sys
import main
from PySide6.QtCore import Qt, QTimer
from claude_net import webcheck as web

origin = "http://127.0.0.1:" + sys.argv[1]
web.INLINE_SITES = web.INLINE_SITES[:-1] + (("Test", origin + "/"),)
web._RELAY_ENTRY = origin + "/next"
web._DIRECT_HOSTS = {"127.0.0.1"}
web._VERIFY_HOST = "127.0.0.1"
web._inline_allowed = lambda url, *a, **kw: url.toString().startswith(origin + "/")
web._parent_window = lambda *args: True
pending = []
web._command_reader = lambda: lambda: [pending.pop()] if pending else []

def embed(win, *args):
    win.setWindowFlag(Qt.Tool)
    win.setWindowOpacity(0)
    win.resize(800, 600)
    return None, lambda: True

web._embed_window = embed
build = web._web_widgets

def inspect(app, index, win, allowed, **kwargs):
    profile, guard, page, view = build(app, index, win, allowed, **kwargs)
    assert profile.isOffTheRecord() and not profile.storageName()
    assert profile.httpCacheType() == profile.HttpCacheType.MemoryHttpCache
    assert profile.persistentCookiesPolicy() == profile.PersistentCookiesPolicy.NoPersistentCookies
    assert "claude_net.engine" not in sys.modules

    def changed(_):
        if win.layout().currentWidget() is view:
            print("visible", flush=True)

    def finished(ok):
        if not ok:
            return app.exit(5)
        print("finished", page.url().path(), flush=True)
        pending.append(b"relay" if page.url().path() == "/" else b"close")

    win.layout().currentChanged.connect(changed)
    page.loadFinished.connect(finished)
    QTimer.singleShot(10000, lambda: app.exit(6))
    return profile, guard, page, view

web._web_widgets = inspect
sys.exit(main.run(["main.py", "--inline-site", "0", str(web._DIRECT_SITE), "1"]))
"""


@unittest.skipUnless(os.name == "nt", "Windows Qt WebEngine")
class ShopSpeed(unittest.TestCase):
    def test_reveal_before_slow_image_and_reuse_only_cacheable_response(self):
        hits, output = self.run_site("home")
        self.assertEqual(output, [b"visible", b"finished /", b"finished /next"])
        self.assertEqual(hits.count("/catalog.json"), 1)
        self.assertEqual(hits.count("/slow.svg"), 2)

    def test_relay_starts_at_invite_without_requesting_store(self):
        hits, output = self.run_site("relay")
        self.assertEqual(output, [b"visible", b"finished /next"])
        self.assertEqual(hits[0], "/next")
        self.assertNotIn("/", hits)

    def run_site(self, entry):
        hits = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append(self.path)
                kind = "text/html"
                body = (b'<h1>Test</h1><script>fetch("/catalog.json")</script>'
                        b'<script src="/app.js"></script><img src="/slow.svg">')
                if self.path == "/catalog.json":
                    kind, body = "application/json", b"[]"
                elif self.path == "/app.js":
                    kind, body = "text/javascript", b"window.ready=true"
                    time.sleep(0.25)
                elif self.path == "/slow.svg":
                    kind, body = "image/svg+xml", b'<svg xmlns="http://www.w3.org/2000/svg"/>'
                    time.sleep(0.7)
                self.send_response(200)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                cache = "public, max-age=600" if self.path == "/catalog.json" else "no-store"
                self.send_header("Cache-Control", cache)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server, tempfile.TemporaryDirectory() as td:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                env = dict(os.environ, LOCALAPPDATA=td, APPDATA=td, QT_QPA_PLATFORM="windows",
                           AINET_INLINE_SERVICE=entry)
                for name in ("AINET_INLINE_JOB", "AINET_INLINE_OWNER"):
                    env.pop(name, None)
                result = subprocess.run(
                    [sys.executable, "-B", "-c", _PROBE, str(server.server_port)],
                    cwd=Path(__file__).resolve().parents[1], env=env, timeout=20, capture_output=True)
            finally:
                server.shutdown()
                thread.join(timeout=3)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace")[-1200:])
        return hits, result.stdout.splitlines()
