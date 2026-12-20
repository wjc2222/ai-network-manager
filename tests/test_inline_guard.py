"""Contract tests for isolated embedded renderer; no real sites or account data."""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from PySide6.QtCore import QUrl

from claude_net import webcheck as web


class InlineGuard(unittest.TestCase):
    def test_direct_page_rejects_missing_and_arbitrary_selections_before_network(self):
        with patch.dict(os.environ, clear=False), patch.object(web, "_parent_window", return_value=True), \
                patch("PySide6.QtCore.QCoreApplication.instance", return_value=None), \
                patch.object(web, "_configure_direct") as configure:
            for name in ("AINET_INLINE_OWNER", "AINET_INLINE_JOB", web._SERVICE_ENV):
                os.environ.pop(name, None)
            self.assertEqual(web.run_inline(0, web._DIRECT_SITE, 99), 2)
            os.environ[web._SERVICE_ENV] = "https://another.example.org/"
            self.assertEqual(web.run_inline(0, web._DIRECT_SITE, 99), 2)
            configure.assert_not_called()

    def test_recharge_referral_is_scoped_to_store_to_relay_home(self):
        store=QUrl(web.INLINE_SITES[6][1])
        self.assertEqual(web._RELAY_ENTRY, "https://aileader.work/r/ob4df79btm")
        self.assertTrue(web._inline_allowed(QUrl(web._RELAY_ENTRY),6,True))
        for ix in range(6):
            self.assertFalse(web._inline_allowed(QUrl(web._RELAY_ENTRY),ix,True))
        for landing in ("https://aileader.work","https://aileader.work/","https://aileader.work:443/"):
            self.assertTrue(web._store_relay_entry(store,QUrl(landing)))
            for origin in ("https://aileader.work/register","https://third.example.org/",
                           "https://www.xiaoxiaoge19top.men.example.org/","http://www.xiaoxiaoge19top.men/"):
                self.assertFalse(web._store_relay_entry(QUrl(origin),QUrl(landing)))
        for url in ("https://aileader.work/register","https://aileader.work/login",
                    "https://aileader.work/?a=1","https://aileader.work/#docs",
                    web._RELAY_ENTRY, "https://aileader.work/r/another","http://aileader.work/",
                    "https://user@aileader.work/","https://aileader.work:123/","https://aileader.work.invalid/"):
            self.assertFalse(web._store_relay_entry(store,QUrl(url)),url)

    def test_verification_component_requires_registration_as_first_party(self):
        register=QUrl("https://aileader.work/register")
        api=QUrl("https://challenges.cloudflare.com/turnstile/v0/api.js")
        for asset in (api,QUrl("https://challenges.cloudflare.com/cdn-cgi/challenge-platform/frame")):
            self.assertFalse(web._inline_allowed(asset,6,True))
            self.assertTrue(web._inline_allowed(asset,6,False))
            self.assertTrue(web._direct_resource_origin(register,asset))
            self.assertFalse(web._inline_allowed(asset,6,False,guest="relay.example.org"))
            for origin in ("https://www.xiaoxiaoge19top.men/register","https://aileader.work/",
                           "https://aileader.work/account","http://aileader.work/register",
                           "https://aileader.work.example.org/register"):
                self.assertFalse(web._direct_resource_origin(QUrl(origin),asset))
        for target in ("https://challenges.cloudflare.com/","https://challenges.cloudflare.com/other",
                       "wss://challenges.cloudflare.com/turnstile/v0/api.js",
                       "https://challenges.cloudflare.com.fake.org/turnstile/v0/api.js"):
            self.assertFalse(web._inline_allowed(QUrl(target),6,False))
        self.assertFalse(web._direct_resource_origin(register,QUrl("https://www.xiaoxiaoge19top.men/a")))
        with patch.dict(os.environ):
            web._configure_direct()
            self.assertIn("EXCLUDE challenges.cloudflare.com",os.environ["QTWEBENGINE_CHROMIUM_FLAGS"])
            web._configure(42311)
            self.assertNotIn("EXCLUDE challenges.cloudflare.com",os.environ["QTWEBENGINE_CHROMIUM_FLAGS"])

    def test_old_sites_are_unchanged_and_same_site_paths_are_inline_only(self):
        self.assertEqual(web.INLINE_SITES[:4],web.SITES)
        self.assertEqual(web.INLINE_SITES[4:],(
            ("IPPure","https://ippure.com/"),("WebRTC","https://browserleaks.com/webrtc"),
            ("第三方服务","https://www.xiaoxiaoge19top.men/")))
        for i,(_,url) in enumerate(web.INLINE_SITES):
            with self.subTest(i=i):
                self.assertTrue(web._inline_allowed(QUrl(url),i,True))
                u=QUrl(url)
                u.setPath("/same/site/path")
                self.assertTrue(web._inline_allowed(u,i,True))
                if i<4:
                    self.assertFalse(web._allowed(u,i,True))
        for url in ("https://ippure.com/other","https://www.ippure.com/report/"):
            self.assertTrue(web._inline_allowed(QUrl(url),4,True))
        self.assertFalse(web._inline_allowed(QUrl("https://ippure.com.example.org/"),4,True))
        self.assertFalse(web._inline_allowed(QUrl("https://claude.ai/"),5,True))

    def test_direct_navigation_subrequests_and_websockets_are_same_site_only(self):
        for url in ("https://www.xiaoxiaoge19top.men/account?m=1","https://www.xiaoxiaoge19top.men/a"):
            for main in (True,False):
                self.assertTrue(web._inline_allowed(QUrl(url),6,main))
        self.assertTrue(web._inline_allowed(QUrl("wss://www.xiaoxiaoge19top.men/socket"),6,False))
        self.assertFalse(web._inline_allowed(QUrl("wss://www.xiaoxiaoge19top.men/socket"),6,True))
        for url in ("https://xiaoxiaoge19top.men/","wss://xiaoxiaoge19top.men/","https://claude.ai",
                    "https://127.0.0.1","https://[::1]/","https://1.1.1.1/",
                    "http://xiaoxiaoge19top.men","https://evil.xiaoxiaoge19top.men/",
                    "data:text/html,hello","file:///C:/Windows/","qrc:/a.js","javascript:alert(1)",
                    "https://xiaoxiaoge19top.men.evil.test/","https://example.org@xiaoxiaoge19top.men/",
                    "https://xiaoxiaoge19top.men:444/","https://xiaoxiaoge19top.men@evil.test/",
                    "wss://unrelated.test","blob:https://xiaoxiaoge19top.men/a"):
            for main in (True,False):
                with self.subTest(url=url,main=main):
                    self.assertFalse(web._inline_allowed(QUrl(url),6,main))

    def test_setup_does_not_mix_direct_and_proxied_processes(self):
        with patch.dict(os.environ,{"HTTPS_PROXY":"http://old.invalid:7890","http_proxy":"old",
                "ALL_PROXY":"https://old.invalid", "NO_PROXY":"*", "QTWEBENGINE_REMOTE_DEBUGGING":"8123",
                "QTWEBENGINE_CHROMIUM_FLAGS":"--ignore-certificate-errors --no-sandbox",
                "ws_proxy":"http://old.invalid"}):
            web._configure_direct()
            flags=os.environ["QTWEBENGINE_CHROMIUM_FLAGS"]
            self.assertIn("--no-proxy-server",flags)
            for key in ("HTTPS_PROXY","http_proxy","ALL_PROXY","NO_PROXY","QTWEBENGINE_REMOTE_DEBUGGING","ws_proxy"):
                self.assertNotIn(key,os.environ)
            self.assertIn("EXCLUDE www.xiaoxiaoge19top.men",flags)
            self.assertNotIn("EXCLUDE xiaoxiaoge19top.men",flags)
            self.assertIn("MAP * ~NOTFOUND",flags)
            self.assertNotIn("ignore-certificate-errors",flags)
            self.assertNotIn("--no-sandbox",flags)
            web._configure(40712)
            flags=os.environ["QTWEBENGINE_CHROMIUM_FLAGS"]
            self.assertIn("--proxy-server=http://127.0.0.1:40712",flags)
            self.assertNotIn("--no-proxy-server",flags)
            self.assertNotIn("xiaoxiaoge19top",flags)

    def test_fixed_ids_and_ports_before_browser_or_owner_lookup(self):
        for args in ((0,0),(0,5),(80,6),(False,6),("0",6),(-1,4),(65536,4),(80,False),
                     (80,-1),(80,7),(80,"1")):
            with self.subTest(args=args),patch.object(web,"_parent_window") as validate:
                self.assertEqual(web.run_inline(*args,99),2)
                validate.assert_not_called()
        for i in range(6):
            self.assertTrue(web._inline_arguments(12345,i))
        self.assertTrue(web._inline_arguments(0,6))
        with patch.object(web,"_parent_window",return_value=False),patch.object(web,"_owner") as owner:
            self.assertEqual(web.run_inline(40005,0,99),2)
            owner.assert_not_called()

    def test_stdin_accepts_only_complete_bounded_commands(self):
        cmds,tail=web._split_commands(b"",b"ignore\nrefresh\nba")
        self.assertEqual((cmds,tail),([b"refresh"],b"ba"))
        cmds,tail=web._split_commands(tail,b"ck\r\nhttps://example.org\nclose\n")
        self.assertEqual((cmds,tail),([b"back",b"close"],b""))
        cmds,tail=web._split_commands(b"",b"x"*1200)
        self.assertLess(len(tail),20)
        self.assertEqual(web._split_commands(tail,b"close\nrefresh\n"),([b"refresh"],b""))

    @unittest.skipUnless(os.name=="nt","Windows HWND and QProcess pipe")
    def test_parent_pid_is_required_and_expired_hosts_are_refused(self):
        with patch("win32gui.IsWindow",return_value=True), \
                patch("win32process.GetWindowThreadProcessId",return_value=(22,1234)):
            self.assertTrue(web._parent_window(88,1234))
            self.assertFalse(web._parent_window(88,1235))
            for bad in (0,-9,2**64,True,"88"):
                self.assertFalse(web._parent_window(bad,1234))
        with patch("win32gui.IsWindow",return_value=False):
            self.assertFalse(web._parent_window(88,1234))

    @unittest.skipUnless(os.name=="nt","Windows embedding and resize")
    def test_embed_sets_child_style_and_parents_before_first_size_then_checks_host(self):
        import win32con
        style=[win32con.WS_POPUP | win32con.WS_CAPTION]
        widget=MagicMock()
        widget.winId.return_value=11
        getrect=MagicMock(side_effect=[(0,0,640,480),(0,0,200,100),
                (0,0,640,480),(0,0,640,480),(0,0,720,300),(0,0,640,480)])
        def setstyle(hwnd,which,value):style[0]=value
        with patch.object(web,"_parent_window",side_effect=[True,True,True,True,False]), \
                patch("PySide6.QtGui.QWindow.fromWinId",return_value=MagicMock()), \
                patch("win32gui.GetWindowLong",side_effect=lambda *_:style[0]), \
                patch("win32gui.SetWindowLong",side_effect=setstyle),patch("win32gui.SetParent") as parent, \
                patch("win32gui.GetParent",return_value=22),patch("win32gui.GetClientRect",getrect), \
                patch("win32gui.ClientToScreen",return_value=(0,0)), \
                patch("win32gui.IsWindow",return_value=True),patch("win32gui.SetWindowPos") as pos:
            foreign,fit=web._embed_window(widget,22,99)
            parent.assert_called_once_with(11,22)
            widget.windowHandle().setParent.assert_called_once_with(foreign)
            self.assertFalse(style[0] & win32con.WS_POPUP)
            self.assertTrue(style[0] & win32con.WS_CHILD)
            self.assertTrue(fit())
            self.assertTrue(fit())
            self.assertFalse(fit())
            self.assertEqual(pos.call_count,2)
            self.assertEqual(pos.call_args.args[2:6],(0,0,720,300))
            widget.show.assert_not_called()

    @unittest.skipUnless(os.name=="nt","Native command pipe")
    def test_native_pipe_reader_handles_split_refresh_and_closed_input(self):
        with patch("win32api.GetStdHandle",return_value=777),patch("win32file.GetFileType",return_value=3), \
                patch("win32pipe.PeekNamedPipe",side_effect=[(b"",0,0),(b"",3,3),(b"",6,6),OSError()]), \
                patch("win32file.ReadFile",side_effect=[(0,b"ref"),(0,b"resh\n")]):
            poll=web._command_reader()
            self.assertEqual([poll(),poll(),poll(),poll()],[[],[],[b"refresh"],[b"close"]])


if __name__=="__main__":
    unittest.main()
