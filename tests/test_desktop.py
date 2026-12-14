import json
import os
import shutil
import socket
import struct
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from claude_net import desktop as d


class DesktopTests(unittest.TestCase):
    def test_profile_will_not_adopt_existing_login(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            user = root / "user"
            user.mkdir()
            cookie = user / "Cookies"
            cookie.write_text("unchanged")
            for p in [user, root, root/"inside"/".."/"user", root.parent/"elsewhere"]:
                with self.assertRaises(d.DesktopError):
                    d._profile(p, root, "claude")
            self.assertEqual(cookie.read_text(), "unchanged")
            fresh = d._profile(root/("a"*32)/"desktop", root, "claude")
            self.assertEqual(d._profile(fresh, root, "claude"), fresh)
            with self.assertRaises(d.DesktopError):
                d._profile(fresh, root, "edge")

    def test_private_environment_and_proxy(self):
        with patch.dict(os.environ, {"CLAUDE_CDP_AUTH":"test", "NO_PROXY":"*", "ANTHROPIC_API_KEY":"test"}):
            path = Path("managed")
            flags, env = d._params(path, 13401, "claude")
            self.assertIn("--proxy-server=http://127.0.0.1:13401", flags)
            self.assertIn("--disable-quic", flags)
            self.assertFalse(any(flag.startswith("--host-resolver-rules") for flag in flags))
            self.assertIn("--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1", d._params(path,13401,"edge")[0])
            self.assertIn("--force-webrtc-ip-handling-policy=disable_non_proxied_udp", flags)
            self.assertNotIn("DIRECT", " ".join(flags))
            self.assertEqual(env["CLAUDE_USER_DATA_DIR"], str(path))
            self.assertEqual(env["HTTP_PROXY"], env["ALL_PROXY"])
            for key in ["CLAUDE_CDP_AUTH","ANTHROPIC_API_KEY"]:
                self.assertNotIn(key, env)
            self.assertNotEqual(env["NO_PROXY"], "*")
            self.assertNotIn("CLAUDE_USER_DATA_DIR", d._params(path, 13401, "edge")[1])

    def test_decline_unmanaged_claude_before_touching_profile(self):
        with patch.object(d, "_unmanaged_claude", return_value=True), patch.object(d,"_listener") as listen, patch.object(d,"_spawn") as start:
            with self.assertRaisesRegex(d.DesktopError, "非本管理器"):
                d._run(None, None, None, 12380, "claude")
        listen.assert_not_called()
        start.assert_not_called()

    def test_managed_web_has_one_fixed_proxy_and_no_direct_or_system_fallback(self):
        for kind in ("edge", "gemini_web", "chrome", "gemini_chrome", "gpt_web", "gpt_chrome", "gpt_app"):
            with self.subTest(kind=kind), patch.dict(os.environ, {"HTTPS_PROXY":"direct://",
                    "NO_PROXY":"*", "EDGE_EXTRA_ARGS":"--no-proxy-server"}):
                args,env = d._params(Path("managed"), 13401, kind)
                self.assertEqual([x for x in args if x.startswith("--proxy-")],
                    ["--proxy-server=http://127.0.0.1:13401", "--proxy-bypass-list=<-loopback>"])
                self.assertIn("--disable-quic", args)
                self.assertIn("--force-webrtc-ip-handling-policy=disable_non_proxied_udp", args)
                self.assertIn("--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1", args)
                self.assertTrue(any(x.startswith("--disable-features=") and
                    "PreconnectManagerDirectFastPath" in x for x in args))
                self.assertNotIn("EDGE_EXTRA_ARGS", env)
                self.assertEqual(env["HTTPS_PROXY"], "http://127.0.0.1:13401")
                self.assertEqual(env["NO_PROXY"], "127.0.0.1,localhost,::1")

    @unittest.skipUnless(os.name=="nt", "Windows mandatory browser policies")
    def test_decline_browser_policy_override_or_unreadable_key_before_launch(self):
        for kind in ("edge", "gemini_web", "chrome", "gemini_chrome", "gpt_web", "gpt_chrome", "gpt_app"):
            for policy in (*d._EDGE_PROXY_POLICIES, "UserDataDir"):
                def get(key, name):
                    if name == policy:
                        return "direct", 1
                    raise FileNotFoundError()
                with self.subTest(kind=kind, policy=policy), patch("winreg.OpenKey"), \
                        patch("winreg.QueryValueEx", side_effect=get), patch.object(d, "_listener") as listener:
                    with self.assertRaisesRegex(d.DesktopError, "资料目录策略" if policy=="UserDataDir" else "代理策略"):
                        d._run(None, None, None, 12380, kind)
                    listener.assert_not_called()
        with patch("winreg.OpenKey", side_effect=PermissionError):
            with self.assertRaisesRegex(d.DesktopError, "无法核对"):
                d.check_edge_proxy_policy()
            with self.assertRaisesRegex(d.DesktopError, "无法核对 Chrome"):
                d.check_chrome_proxy_policy()
        with patch("winreg.OpenKey"), patch("winreg.QueryValueEx", side_effect=FileNotFoundError), \
                patch("winreg.QueryInfoKey", return_value=(0,1,0)):
            with self.assertRaisesRegex(d.DesktopError, "路由策略"):
                d.check_edge_proxy_policy()
            with self.assertRaisesRegex(d.DesktopError, "Chrome 路由策略"):
                d.check_chrome_proxy_policy()
        with patch("winreg.OpenKey", side_effect=FileNotFoundError) as open_key:
            import winreg
            d.check_chrome_proxy_policy()
            self.assertEqual(open_key.call_count, 2)
            for scope in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                open_key.assert_any_call(scope,r"SOFTWARE\Policies\Google\Chrome")

    def test_managed_web_rejects_unexpected_loopback_tcp_even_at_startup(self):
        from types import SimpleNamespace as S
        for kind in ("edge", "gemini_web", "chrome", "gemini_chrome", "gpt_web", "gpt_chrome", "gpt_app"):
            app=d.ManagedApp(None,None,123,None,kind,Path("."))
            peer=S(pid=124,raddr=S(ip="127.0.0.1",port=7897),status="SYN_SENT",family=socket.AF_INET)
            with patch.object(app,"_pids",return_value={123,124}), patch.object(app,"_close") as close, \
                    patch("psutil.net_connections",return_value=[peer]):
                peer.pid=123
                app.audit(32001)
                self.assertFalse(app.proxy_observed)
                close.assert_not_called()
                peer.pid=124
                with self.assertRaisesRegex(d.DesktopError,"回环端口"):
                    app.audit(32001)
                close.assert_called_once_with(False)

    def test_chrome_default_urls_exact_profile_and_job(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve()
            owner=root/("c"*32)
            exe=root/"chrome.exe"
            for launch,kind,leaf,url in (
                (d.open_chrome,"chrome","claude-chrome","https://claude.ai/"),
                (d.open_gemini_chrome,"gemini_chrome","gemini-chrome","https://gemini.google.com/app"),
            ):
                path=owner/leaf
                with self.subTest(kind=kind), patch.object(d,"chrome_executable",return_value=exe), \
                        patch.object(d,"check_chrome_proxy_policy") as policy, \
                        patch.object(d,"check_edge_proxy_policy") as edge, \
                        patch.object(d,"_listener") as listener, patch.object(d,"_spawn_pinned") as spawn, \
                        patch.object(d,"_evidence") as evidence:
                    app=launch(path,13401,trusted_root=root)
                    policy.assert_called_once_with()
                    edge.assert_not_called()
                    listener.assert_called_once_with(13401)
                    self.assertIs(app,spawn.return_value)
                    evidence.assert_called_once()
                    self.assertEqual(evidence.call_args.args[:2], (app,13401))
                    binary,flags,env,*binding=spawn.call_args.args
                    self.assertEqual(binary,exe)
                    self.assertEqual(binding,[kind,path,root])
                    self.assertEqual(flags[-2:],["--new-window",url])
                    self.assertIn("--disable-extensions",flags)
                    self.assertIn("--disable-sync",flags)
                    self.assertIn("--proxy-server=http://127.0.0.1:13401",flags)
                    self.assertIn(f"--user-data-dir={path}",flags)
                    self.assertEqual(Path(env["USERPROFILE"]),path/".cnm-home")
                    self.assertEqual(d.profile_status(owner,root)[leaf],"已绑定")
                    with self.assertRaises(d.DesktopError):
                        d._profile(path,root,"edge")

    def test_chrome_does_not_open_arbitrary_addresses_or_other_browsers(self):
        with patch.object(d,"chrome_executable",return_value=Path("chrome.exe")), \
                patch.object(d,"check_chrome_proxy_policy"), patch.object(d,"_listener") as listener:
            for url in ("https://example.org/", "https://claude.ai.evil.test/",
                        "https://claude.ai/?next=https://example.org", "file:///x", "--no-proxy-server"):
                with self.subTest(url=url), self.assertRaisesRegex(d.DesktopError,"指定"):
                    d.open_chrome(None,13401,url)
            with self.assertRaisesRegex(d.DesktopError,"指定"):
                d._run(None,None,None,13401,"gemini_chrome","https://example.org/")
            listener.assert_not_called()

    def test_chatgpt_launches_only_owned_browsers_with_fixed_url_and_clean_environment(self):
        targets = (
            (d.open_gpt_web, "gpt_web", "gpt-edge", "edge", ["--new-window", d.CHATGPT_URL]),
            (d.open_gpt_chrome, "gpt_chrome", "gpt-chrome", "chrome", ["--new-window", d.CHATGPT_URL]),
            (d.open_gpt_app, "gpt_app", "gpt-app", "edge", ["--app=" + d.CHATGPT_URL]),
        )
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
            "CODEX_HOME": "fixture-home", "OPENAI_API_KEY": "fixture-key", "OPENAI_BASE_URL": "fixture-url",
        }):
            root = Path(tmp).resolve() / "profiles"
            owner = root / ("c" * 32)
            for launch, kind, leaf, host, tail in targets:
                path = owner / leaf
                exe = Path("msedge.exe" if host == "edge" else "chrome.exe")
                with self.subTest(kind=kind), patch.object(d, host+"_executable", return_value=exe), \
                        patch.object(d, "check_"+host+"_proxy_policy") as policy, \
                        patch.object(d, "_listener"), patch.object(d, "_evidence") as evidence, \
                        patch.object(d, "_spawn_pinned") as spawn:
                    handle = launch(path, 24321, trusted_root=root)
                    policy.assert_called_once_with()
                    binary, args, env, *binding = spawn.call_args.args
                    self.assertEqual((binary, binding), (exe, [kind, path, root]))
                    self.assertEqual(args[-len(tail):], tail)
                    self.assertEqual("--new-window" in args, kind != "gpt_app")
                    self.assertIn("--user-data-dir="+str(path), args)
                    self.assertTrue({"CODEX_HOME","OPENAI_API_KEY","OPENAI_BASE_URL"}.isdisjoint(env))
                    self.assertEqual(Path(env["APPDATA"]), path/".cnm-home"/"AppData"/"Roaming")
                    self.assertIs(handle, spawn.return_value)
                    self.assertEqual(evidence.call_args.args[:2], (handle, 24321))
                    wrong = owner / ("browser" if kind=="gpt_web" else "gpt-edge")
                    with self.assertRaises(d.DesktopError):
                        launch(wrong, 24321, trusted_root=root)
                    with self.assertRaisesRegex(d.DesktopError, "内置"):
                        d._run(exe, path, root, 24321, kind, "https://example.invalid")
                    spawn.assert_called_once()
        with patch.object(d,"chrome_executable",side_effect=d.DesktopError("missing")), \
                patch.object(d,"edge_executable") as fallback, patch.object(d,"_run") as start:
            for launch in (d.open_chrome, d.open_gemini_chrome):
                with self.assertRaisesRegex(d.DesktopError,"missing"):
                    launch(None,13401)
            fallback.assert_not_called()
            start.assert_not_called()

    @unittest.skipUnless(os.name=="nt", "Windows installation path")
    def test_chrome_searches_installed_program_files_and_ignores_path(self):
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {
                "ProgramFiles":td, "ProgramFiles(x86)":td, "PATH":td}):
            root=Path(td)
            (root/"chrome.exe").touch()
            with self.assertRaisesRegex(d.DesktopError,"Chrome"):
                d.chrome_executable()
            installed=root/"Google/Chrome/Application/chrome.exe"
            installed.parent.mkdir(parents=True)
            installed.touch()
            self.assertEqual(d.chrome_executable(),installed)

    def test_secure_urls_and_ports(self):
        for item in ["file:///u", "https://user:pass@example.test/", "--system", "https://example.test\\local", "http://example.test"]:
            with self.assertRaises(d.DesktopError):
                d._safe_url(item)
        self.assertEqual(d._safe_url("https://example.test/path"), "https://example.test/path")
        for value in [0, 65536, True, "1234", -5]:
            with self.assertRaises(d.DesktopError):
                d._port(value)

    def test_future_asar_requires_guard_and_profile_setter_in_main(self):
        entry = b'let e=process.env.CLAUDE_USER_DATA_DIR;a.app.setPath("userData",e);if(!process.env.CLAUDE_USER_DATA_DIR){};a.app.requestSingleInstanceLock()'
        pkg = json.dumps({"main":"main.js"}).encode()
        def archive(body):
            h = json.dumps({"files":{"package.json":{"size":len(pkg),"offset":"0"},"main.js":{"size":len(body),"offset":str(len(pkg))}}}).encode()
            return struct.pack("<IIII", 4, 8+len(h), 4+len(h), len(h))+h+pkg+body
        with tempfile.TemporaryDirectory() as td:
            ar = Path(td)/"app.asar"
            ar.write_bytes(archive(entry))
            self.assertTrue(d._asar_support(ar))
            ar.write_bytes(archive(entry.replace(b'setPath("userData"', b'getPath("userData"')))
            self.assertFalse(d._asar_support(ar))

    def test_failure_after_launch_closes_just_this_job(self):
        stub = MagicMock()
        with tempfile.TemporaryDirectory() as td:
            path = Path(td).resolve()
            with patch.object(d,"_listener"), patch.object(d,"_unmanaged_claude",return_value=False), patch.object(d,"_spawn_pinned",return_value=stub), patch.object(d,"_evidence",side_effect=d.DesktopError("missing evidence")):
                with self.assertRaisesRegex(d.DesktopError, "missing evidence"):
                    d._run(Path("fake"), path/("1"*32)/"desktop", path, 13401, "claude")
        stub._close.assert_called_once_with(False)

    def test_audit_detects_owned_bypass_and_ignores_unrelated_tcp(self):
        from types import SimpleNamespace as S
        a = d.ManagedApp(None,None,123,None,"test",Path("."))
        def peer(pid,ip,port):
            return S(pid=pid,raddr=S(ip=ip,port=port),status="ESTABLISHED",family=socket.AF_INET)
        with patch.object(a,"_pids",return_value={123}), patch.object(a,"_close") as close, patch("psutil.net_connections",return_value=[peer(333,"203.0.113.1",80),peer(123,"127.0.0.1",3333)]):
            a.audit(3333)
            self.assertTrue(a.proxy_observed)
            close.assert_not_called()
        with patch.object(a,"_pids",return_value={123}), patch.object(a,"_close") as close, patch("psutil.net_connections",return_value=[peer(123,"2001:db8::1",80)]):
            with self.assertRaisesRegex(d.DesktopError,"非回环"):
                a.audit(3333)
            close.assert_called_once_with(False)

    def test_green_status_requires_established_ipv4_in_the_job_to_the_exact_port(self):
        from types import SimpleNamespace as S
        cases=[(123,"127.0.0.1",32001,"SYN_SENT",socket.AF_INET),
               (123,"127.0.0.1",32001,"TIME_WAIT",socket.AF_INET),
               (123,"127.0.0.1",32002,"ESTABLISHED",socket.AF_INET),
               (123,"::ffff:127.0.0.1",32001,"ESTABLISHED",socket.AF_INET6),
               (789,"127.0.0.1",32001,"ESTABLISHED",socket.AF_INET)]
        rows=[S(pid=p,raddr=S(ip=i,port=n),status=s,family=f) for p,i,n,s,f in cases]
        a=d.ManagedApp(None,None,123,None,"test",Path("."))
        with patch.object(a,"_pids",return_value={123}), patch("psutil.net_connections",return_value=rows):
            a.audit(32001)
            self.assertFalse(a.proxy_observed)

    @unittest.skipUnless(os.name=="nt","Windows Job Object")
    def test_windows_job_owns_descendants_and_loopback_probe(self):
        # Runs only two Python fixtures, with no DNS or external network access.
        import psutil
        with tempfile.TemporaryDirectory() as td, socket.socket() as listener:
            root=Path(td).resolve()
            profile=d._profile(root/("1"*32)/"desktop",root,"claude")
            listener.bind(("127.0.0.1",0))
            listener.listen()
            port=listener.getsockname()[1]
            d._listener(port)
            code = """import socket,sys,pathlib,time,subprocess
p=pathlib.Path(sys.argv[1]); child=subprocess.Popen([sys.executable,"-I","-B","-c","import time; time.sleep(60)"])
(p/"Local State").write_text(str(child.pid))
s=socket.create_connection(("127.0.0.1",int(sys.argv[2])));time.sleep(60)"""
            since=time.time()
            env=d._params(profile,port,"claude")[1]
            app=d._spawn_pinned(Path(sys.executable),["-I","-B","-c",code,str(profile),str(port)],env,"claude",profile,root)
            try:
                d._evidence(app,port,since)
                self.assertTrue(app.proxy_observed and app.profile_observed)
                child_pid=int((profile/"Local State").read_text())
                self.assertEqual(app.pids(),{app.pid,child_pid})
                self.assertNotIn(os.getpid(),app.pids())
                with self.assertRaises(OSError):
                    profile.rename(profile.with_name("substituted"))
                with self.assertRaises(d.DesktopStopError):
                    d.ensure_stopped()
                with self.assertRaisesRegex(d.DesktopError,"正在使用"):
                    d._spawn(Path(sys.executable),["-c","pass"],dict(os.environ),"fixture",profile)
                child=psutil.Process(child_pid)
                proc=psutil.Process(app.pid)
            finally:
                app._close(False)
            self.assertFalse(app.is_running())
            d.ensure_stopped()
            self.assertFalse(child.is_running())
            self.assertFalse(proc.is_running())
            self.assertEqual(len(psutil.wait_procs([child,proc],timeout=5)[1]),0)

    def test_legacy_marker_is_bound_without_reading_or_changing_login_state(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp).resolve()/"profiles"
            account=root/("a"*32)
            self.assertEqual(d.profile_status(account,root),dict.fromkeys(
                ("desktop","browser","gemini-web","antigravity","claude-chrome","gemini-chrome",
                 "gpt-edge","gpt-chrome","gpt-app"),"未创建"))
            self.assertFalse(root.exists())
            folder=account/"desktop"
            folder.mkdir(parents=True)
            mark=folder/d._MARK
            legacy=b"ClaudeNetworkManager/claude/v1\r\n"
            mark.write_bytes(legacy)
            sentinel=folder/"Cookies"
            sentinel.write_bytes(b"fixture-only")
            self.assertEqual(d.profile_status(account,root)["desktop"],"旧版待核验")
            self.assertFalse((root/d._INDEX).exists())
            self.assertEqual(d._profile(folder,root,"claude"),folder)
            self.assertEqual(d.profile_status(account,root)["desktop"],"已绑定")
            self.assertEqual(mark.read_bytes(),legacy)
            self.assertEqual(sentinel.read_bytes(),b"fixture-only")
            copied=root/("b"*32)/"desktop"
            shutil.copytree(folder,copied)
            self.assertEqual(d.profile_status(copied.parent,root)["desktop"],"异常")
            with self.assertRaises(d.DesktopError):d._profile(copied,root,"claude")

    def test_replaced_copied_wrong_or_downgraded_profiles_do_not_bind(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            account=root/("a"*32)
            original=d._profile(account/"browser",root,"edge")
            moved=account/"backup"
            original.rename(moved)
            self.assertEqual(d.profile_status(account,root)["browser"],"异常")
            with self.assertRaises(d.DesktopError):d._profile(original,root,"edge")
            self.assertFalse(original.exists())
            shutil.copytree(moved,original)
            self.assertEqual(d.profile_status(account,root)["browser"],"异常")
            copied=root/("b"*32)/"browser"
            shutil.copytree(moved,copied)
            self.assertEqual(d.profile_status(copied.parent,root)["browser"],"异常")
            (original/d._BIND).rename(account/"saved-binding")
            (original/d._MARK).write_bytes(b"ClaudeNetworkManager/edge/v1\n")
            self.assertEqual(d.profile_status(account,root)["browser"],"异常")
            with self.assertRaises(d.DesktopError):d._profile(original,root,"edge")
            with self.assertRaises(d.DesktopError):d._profile(account/"desktop",root,"edge")

    def test_hardlinked_payload_and_marker_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            folder=d._profile(root/("e"*32)/"browser",root,"edge")
            sentinel=root/"synthetic"
            sentinel.write_bytes(b"unchanged")
            nested=folder/"Default"/"Network"
            nested.mkdir(parents=True)
            os.link(sentinel,nested/"Cookies")
            with self.assertRaises(d.DesktopError):d._profile(folder,root,"edge")
            self.assertEqual(d.profile_status(folder.parent,root)["browser"],"异常")
            self.assertEqual(sentinel.read_bytes(),b"unchanged")
            second=d._profile(root/("b"*32)/"desktop",root,"claude")
            os.link(second/d._MARK,root/"also-marker")
            self.assertEqual(d.profile_status(second.parent,root)["desktop"],"异常")

    @unittest.skipUnless(os.name=="nt", "Windows extended-length paths")
    def test_deep_edge_cache_can_reopen_and_still_rejects_hardlinks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            path = d._profile(root / ("d"*32) / "gpt-app", root, "gpt_app")
            # Use the extended path for the fixture's own setup and teardown,
            # independent of the machine's LongPathsEnabled setting.
            with tempfile.TemporaryDirectory(dir="\\\\?\\" + str(path)) as cache:
                deep = Path(cache) / ("resources-"*9) / ("providers-"*9) / "language-models"
                deep.mkdir(parents=True)
                data = deep / "config.bin"
                self.assertGreater(len(str(deep).removeprefix("\\\\?\\")), 260)
                data.write_bytes(b"synthetic cache")
                self.assertEqual(d._profile(path, root, "gpt_app"), path)
                os.link(data, deep / "linked.bin")
                with self.assertRaisesRegex(d.DesktopError, "硬链接"):
                    d._profile(path, root, "gpt_app")

    @unittest.skipUnless(os.name=="nt","NTFS junction")
    def test_nested_directory_junction_cannot_redirect_account_cache(self):
        import _winapi
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            folder=d._profile(root/("c"*32)/"browser",root,"edge")
            elsewhere=root/"unmanaged"
            elsewhere.mkdir()
            _winapi.CreateJunction(str(elsewhere),str(folder/"Default"))
            self.assertEqual(d.profile_status(folder.parent,root)["browser"],"异常")
            with self.assertRaises(d.DesktopError):d._profile(folder,root,"edge")
            self.assertEqual(list(elsewhere.iterdir()),[])

    @unittest.skipUnless(os.name=="nt","NTFS WinINET compatibility junctions")
    def test_only_exact_single_hop_wininet_alias_is_accepted(self):
        import _winapi,ctypes
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            for i,case in enumerate(("valid","unmarked","wrong-name","elsewhere","second-hop","nested","wrong-base")):
                path=d._profile(root/(f"{i:032x}")/"browser",root,"edge")
                base=path/".cnm-home"/"AppData"/"Local"/"Microsoft"/"Windows"/"INetCache"
                if case=="wrong-base":base=path/"Default"/"INetCache"
                base.mkdir(parents=True)
                target=base/"IE"
                unrelated=path/"unrelated"
                unrelated.mkdir()
                if case=="second-hop":
                    _winapi.CreateJunction(str(unrelated),str(target))
                else:
                    target.mkdir()
                if case=="nested":
                    _winapi.CreateJunction(str(unrelated),str(target/"forward"))
                link=base/("Content.IE6" if case=="wrong-name" else "Content.IE5")
                _winapi.CreateJunction(str(unrelated if case=="elsewhere" else target),str(link))
                if case!="unmarked":
                    self.assertTrue(ctypes.windll.kernel32.SetFileAttributesW(str(link),6))
                with self.subTest(case=case):
                    if case=="valid":
                        self.assertEqual(d._profile(path,root,"edge"),path)
                        self.assertEqual(d.profile_status(path.parent,root)["browser"],"已绑定")
                    else:
                        with self.assertRaises(d.DesktopError):d._profile(path,root,"edge")
                        self.assertEqual(d.profile_status(path.parent,root)["browser"],"异常")

    def test_live_status_tolerates_vanished_cache_but_not_missing_ownership(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            path=d._profile(root/("c"*32)/"desktop",root,"claude")
            tmpcache=path/"evicted"
            tmpcache.write_bytes(b"mock")
            original=os.stat
            def racing(filename,*args,**kwargs):
                if str(filename).removeprefix("\\\\?\\")==str(tmpcache):
                    raise FileNotFoundError
                return original(filename,*args,**kwargs)
            with patch("os.stat",side_effect=racing):
                self.assertEqual(d.profile_status(path.parent,root)["desktop"],"已绑定")
            (path/d._MARK).rename(path/"old-marker")
            self.assertEqual(d.profile_status(path.parent,root)["desktop"],"异常")

    def test_account_and_application_specific_environment(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ,{
            "USERPROFILE":"shared","APPDATA":"shared","TEMP":"shared","CLAUDE_CONFIG_DIR":"shared",
            "CLAUDE_CODE_OAUTH_TOKEN":"shared","ANTHROPIC_API_KEY":"shared","NODE_OPTIONS":"shared",
            "XDG_CONFIG_HOME":"shared","ELECTRON_RUN_AS_NODE":"shared"}):
            root=Path(temp).resolve()
            got=[]
            for account in ("c"*32,"d"*32):
                for name,kind in (("desktop","claude"),("browser","edge"),("web-check","check")):
                    path=d._profile(root/account/name,root,kind)
                    _,env=d._params(path,40219,kind)
                    for key in ("TEMP","TMP","TMPDIR","HOME","USERPROFILE","APPDATA","LOCALAPPDATA",
                                "XDG_CONFIG_HOME","XDG_CACHE_HOME","XDG_STATE_HOME"):
                        self.assertTrue(Path(env[key]).is_relative_to(path))
                        self.assertTrue(Path(env[key]).is_dir())
                    if kind=="claude":
                        self.assertEqual(Path(env["CLAUDE_CONFIG_DIR"]),path/"cli")
                        self.assertTrue((path/"cli").is_dir())
                    else:
                        self.assertNotIn("CLAUDE_CONFIG_DIR",env)
                    for key in ("CLAUDE_CODE_OAUTH_TOKEN","ANTHROPIC_API_KEY","NODE_OPTIONS","ELECTRON_RUN_AS_NODE"):
                        self.assertNotIn(key,env)
                    got.append(env["TEMP"])
            self.assertEqual(len(set(got)),6)
            self.assertEqual(os.environ["TEMP"],"shared")

    @unittest.skipUnless(os.name=="nt","Windows Job Object")
    def test_failed_job_assignment_never_resumes_root_and_confirms_exit(self):
        import win32job,win32process
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp).resolve()
            marker=p/"ran"
            code="import pathlib,sys;pathlib.Path(sys.argv[1]).write_text('unexpected')"
            with patch.object(win32job,"AssignProcessToJobObject",side_effect=OSError("synthetic")), \
                 patch.object(win32process,"ResumeThread") as resume:
                with self.assertRaisesRegex(d.DesktopError,"约束应用"):
                    d._spawn(Path(sys.executable),["-I","-B","-c",code,str(marker)],dict(os.environ),"fixture",p)
                resume.assert_not_called()
            d.ensure_stopped()
            self.assertFalse(marker.exists())

    @unittest.skipUnless(os.name=="nt","Windows Job Object")
    def test_verification_failure_keeps_handles_and_blocks_next_launch(self):
        import win32job,win32event
        job,proc,mutex=MagicMock(),MagicMock(),MagicMock()
        app=d.ManagedApp(job,proc,111,mutex,"test",Path("unused"))
        with patch.object(d,"_OPEN",{app}),patch.object(app,"_pids",return_value=set()), \
             patch.object(win32job,"QueryInformationJobObject",side_effect=OSError("fixture")), \
             patch.object(d,"_listener") as listen:
            with self.assertRaises(d.DesktopStopError):app._close(False)
            self.assertTrue(app._stop_pending)
            self.assertIn(app,d._OPEN)
            mutex.Close.assert_not_called()
            with self.assertRaises(d.DesktopStopError):d._run(None,None,None,40080,"edge")
            listen.assert_not_called()
            with patch.object(win32job,"QueryInformationJobObject",return_value={"ActiveProcesses":0}), \
                 patch.object(win32event,"WaitForSingleObject",return_value=win32event.WAIT_OBJECT_0):
                d.ensure_stopped()
                self.assertFalse(d._OPEN)
                mutex.Close.assert_called_once()

    def test_refuse_unowned_stop(self):
        for item in (None, 1, "Claude.exe"):
            with self.assertRaises(d.DesktopError):
                d.stop(item)


if __name__=="__main__":
    unittest.main()
