"""Use synthetic .invalid origins and a non-forwarding loopback CONNECT sink."""
import os
import socketserver
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QUrl
from claude_net import webcheck as web


class PageGuardTests(unittest.TestCase):
    def test_fixed_order_and_exact_navigation(self):
        self.assertEqual(tuple(x[1] for x in web.SITES),
                         ("https://ip.net.coffee/", "https://ip.net.coffee/claude",
                          "https://ping0.cc/", "https://fuck-claude.com/"))
        for ix, (_, url) in enumerate(web.SITES):
            self.assertTrue(web._allowed(QUrl(url),ix,True))
            self.assertTrue(web._allowed(QUrl(url+"?sample=1"),ix,True))
            self.assertFalse(web._allowed(QUrl(url),(ix+1)%4,True))
        for bad in ("http://ip.net.coffee/", "https://ip.net.coffee:444/",
                    "https://user@ip.net.coffee/", "https://ip.net.coffee.evil.invalid/",
                    "https://ip.net.coffee/elsewhere","https://ip.net.coffee/claude"):
            self.assertFalse(web._allowed(QUrl(bad),0,True))

    def test_local_protocols_and_local_subresources_are_refused(self):
        for bad in ("file:///C:/private","qrc:/secret", "data:text/html,hi", "javascript:alert(1)",
                    "http://example.invalid/","blob:https://ip.net.coffee/123","claude://auth",
                    "https://localhost/", "https://127.1/","https://2130706433/","https://0x7f000001/",
                    "https://printer.local/","https://[::ffff:127.0.0.1]/","https://[::1]/",
                    "https://192.168.1.1/","https://169.254.169.254/","https://device.lan/"):
            with self.subTest(bad=bad):
                self.assertFalse(web._allowed(QUrl(bad),0,False))
                self.assertFalse(web._allowed(QUrl(bad),0,True))
        self.assertTrue(web._allowed(QUrl("https://static.example.invalid/a.js"),0,False))
        self.assertTrue(web._allowed(QUrl("wss://socket.example.invalid/"),2,False))

    def test_no_ambient_overrides_and_no_direct_fallback(self):
        with patch.dict(os.environ, {"QTWEBENGINE_DISABLE_SANDBOX":"1","QTWEBENGINE_REMOTE_DEBUGGING":"9000",
                                      "QTWEBENGINE_CHROMIUM_FLAGS":"--no-proxy-server --ignore-certificate-errors",
                                      "NO_PROXY":"*","HTTPS_PROXY":"invalid"}):
            web._configure(43923)
            flags=os.environ["QTWEBENGINE_CHROMIUM_FLAGS"]
            for name in ("QTWEBENGINE_DISABLE_SANDBOX","QTWEBENGINE_REMOTE_DEBUGGING"):
                self.assertNotIn(name,os.environ)
            self.assertIn("--proxy-server=http://127.0.0.1:43923",flags)
            self.assertIn("disable_non_proxied_udp",flags)
            self.assertIn("--disable-quic",flags)
            for unsafe in ("direct://","--no-proxy-server","ignore-certificate-errors","--no-sandbox"):
                self.assertNotIn(unsafe,flags)
            self.assertEqual(os.environ["NO_PROXY"],"")
        for port in (True,0,65536,"123"):
            with self.assertRaises(ValueError): web._configure(port)

    def test_bad_site_or_owner_cannot_start_browser(self):
        for bad in (-1,4,"0",True,None):
            self.assertEqual(web.run_webcheck(4401,bad),2)
        with patch.object(web,"_owner",side_effect=ValueError), patch.object(web,"_configure") as env:
            self.assertIn(web.run_webcheck(4467,0),(2,3))
            env.assert_not_called()

    @unittest.skipUnless(os.name=="nt","Windows WebEngine smoke test")
    def test_webengine_off_record_reaches_loopback_proxy_and_stops_when_owner_changes(self):
        destinations=[]
        class Reject(socketserver.StreamRequestHandler):
            def handle(self):
                self.connection.settimeout(3)
                line=self.rfile.readline(1024)
                if line.startswith(b"CONNECT "):
                    destinations.append(line.split()[1])
                self.wfile.write(b"HTTP/1.1 502 No upstream\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        script = r"""
import os,sys
from claude_net import webcheck as w
from PySide6.QtCore import QTimer
w.SITES=tuple(("Test "+str(i),f"https://probe{i}.invalid/") for i in range(4))
state=[1]
def owner(port,*,manager_pid):
    assert manager_pid==os.getppid()
    return (99,state[0])
w._owner=owner
build=w._build
def inspect(*args):
    win=build(*args)
    profile,guard,page,view,group,timer=win._check_widgets
    assert profile.isOffTheRecord()
    assert not profile.storageName()
    assert profile.persistentCookiesPolicy() == profile.PersistentCookiesPolicy.NoPersistentCookies
    assert profile.httpCacheType() == profile.HttpCacheType.NoCache
    assert page.profile() is profile
    assert len(group.buttons())==4
    assert page.createWindow(None) is None and page.chooseFiles(None)==[]
    assert page.javaScriptConfirm(None)==False
    assert not page.settings().testAttribute(page.settings().WebAttribute.JavascriptCanOpenWindows)
    QTimer.singleShot(1200,lambda:group.button(3).click())
    def finish():
        if "加载失败" in win.windowTitle() and "未验证" in win.windowTitle():
            print("error-labelled",flush=True)
        state[0]=2
    QTimer.singleShot(3000,finish)
    QTimer.singleShot(9500,lambda:args[0].exit(5))
    print("profile-ok",flush=True)
    return win
w._build=inspect
sys.exit(w.run_webcheck(int(sys.argv[1]),0))
"""
        with socketserver.ThreadingTCPServer(("127.0.0.1",0),Reject) as server, tempfile.TemporaryDirectory() as td:
            thread=threading.Thread(target=server.serve_forever,daemon=True)
            thread.start()
            try:
                env=dict(os.environ,LOCALAPPDATA=td,APPDATA=td,QT_QPA_PLATFORM="offscreen",PYTHONIOENCODING="utf-8")
                p=subprocess.run([sys.executable,"-B","-c",script,str(server.server_address[1])],
                    env=env,cwd=Path(__file__).resolve().parents[1],timeout=25,capture_output=True)
            finally:
                server.shutdown()
                thread.join(timeout=3)
            self.assertEqual(p.returncode,4,p.stderr.decode(errors="replace")[-1200:])
            self.assertIn(b"profile-ok",p.stdout)
            self.assertIn(b"error-labelled",p.stdout)
            self.assertIn(b"probe0.invalid:443",destinations)
            self.assertIn(b"probe3.invalid:443",destinations)


if __name__=="__main__":
    unittest.main()
