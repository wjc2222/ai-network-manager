"""Session routing tests. No installed app, account store or network is used."""
import queue
import socket
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from claude_net import engine
from claude_net.desktop import DesktopError, DesktopStopError, ManagedApp
from claude_net.session import Session


TARGETS = {
    "gemini_web": ("open_gemini_web", "gemini-web", "Gemini 网页版"),
    "chrome": ("open_chrome", "claude-chrome", "Claude 网页版 · Chrome"),
    "gemini_chrome": ("open_gemini_chrome", "gemini-chrome", "Gemini 网页版 · Chrome"),
    "antigravity": ("launch_antigravity", "antigravity", "Antigravity"),
    "gpt_web": ("open_gpt_web", "gpt-edge", "ChatGPT 网页版 · Edge"),
    "gpt_chrome": ("open_gpt_chrome", "gpt-chrome", "ChatGPT 网页版 · Chrome"),
    "gpt_app": ("open_gpt_app", "gpt-app", "ChatGPT 独立网页窗口"),
}


class GeminiAndAntigravitySession(unittest.TestCase):
    def setUp(self):
        self.root = Path("synthetic-profiles")
        self.account = dict(id="a" * 32, residential={}, expected="1.1.1.1")
        self.sub = dict(nodes=[dict(name="fixture", port=1010)])
        self.base = self.root / self.account["id"]
        self.events = queue.Queue()
        self.steps = []
        self.apps = SimpleNamespace(DesktopError=DesktopError, DesktopStopError=DesktopStopError,
                                    stop=Mock(), ensure_stopped=Mock())
        self.core = SimpleNamespace(port=23456, start=Mock(), alive=Mock(return_value=True),
                                    verify=Mock(side_effect=self.verify), stop=Mock())
        self.factory = Mock(return_value=self.core)
        self.handles = {}
        launchers = [t[0] for t in TARGETS.values()] + ["launch", "open_browser", "open_webcheck"]
        for i, name in enumerate(launchers):
            handle = SimpleNamespace(pids=Mock(return_value={400+i}), is_running=Mock(return_value=True))
            self.handles[name] = handle
            def open_window(*args, method=name, **kwargs):
                self.steps.append(method)
                return self.handles[method]
            setattr(self.apps, name, Mock(side_effect=open_window))
        self.session = Session(lambda k, d: self.events.put((k, d)), core=self.factory,
                               locate=lambda: "fake", apps=self.apps)
        self.sample = self.enterContext(patch("claude_net.session.observe.sample",
                                             return_value={"status": "proxy_observed"}))
        self.edge_policy = self.enterContext(patch("claude_net.desktop.check_edge_proxy_policy"))
        self.chrome_policy = self.enterContext(patch("claude_net.desktop.check_chrome_proxy_policy"))
        self.enterContext(patch("claude_net.session.profile_root", return_value=self.root))
        self.enterContext(patch("claude_net.model.profile_root", return_value=self.root))
        self.addCleanup(self.finish)

    def verify(self):
        self.steps.append("verify")
        return dict(ip=self.account["expected"], probes=["first", "second"])

    def wait(self, kind):
        for _ in range(30):
            event, data = self.events.get(timeout=3)
            if event == kind:
                return data
            if event in ("ended", "failed", "stop_failed"):
                self.fail(f"{event} before {kind}")
        self.fail(f"missing {kind}")

    def finish(self):
        self.apps.stop.side_effect = None
        if self.session.thread is not None:
            self.session.stop()
            self.session.thread.join(3)
        self.assertFalse(self.session.active)

    def test_each_initial_target_uses_its_own_verified_profile_and_job(self):
        for target, (launcher, suffix, caption) in TARGETS.items():
            with self.subTest(target=target):
                self.steps.clear()
                self.session.start(self.account, self.sub, target)
                self.wait("verified")
                self.assertEqual(self.wait("app")["which"], target)
                self.assertEqual(self.steps, ["verify", launcher])
                getattr(self.apps, launcher).assert_called_once_with(
                    self.base / suffix, self.core.port, trusted_root=self.root)
                self.session.request("refresh")
                self.assertIn(caption, self.wait("sockets")["summary"])
                self.sample.assert_called_with(self.handles[launcher].pids, self.core.port)
                self.finish()
                self.wait("ended")
                self.apps.stop.assert_called_with(self.handles[launcher])
        self.apps.open_browser.assert_not_called()
        self.assertEqual(self.core.stop.call_count, len(TARGETS))

    def test_each_live_request_rechecks_and_tracks_separate_handles(self):
        self.session.start(self.account, self.sub)
        generation = self.wait("verified")["generation"]
        for target, (launcher, suffix, caption) in TARGETS.items():
            self.session.request(target, generation=generation)
            result = self.wait("recheck")
            self.assertTrue(result["launch"])
            self.assertFalse(result["manual"])
            self.assertEqual(result["generation"], generation)
            self.assertEqual(self.wait("app")["which"], target)
            self.assertIn(caption, self.wait("sockets")["summary"])
            self.assertEqual(self.steps[-2:], ["verify", launcher])
            getattr(self.apps, launcher).assert_called_once_with(
                self.base / suffix, self.core.port, trusted_root=self.root)
        count = self.core.verify.call_count
        self.session.request("gemini_web")
        self.assertIn("已在运行", self.wait("log")["message"])
        self.assertEqual(self.core.verify.call_count, count)
        self.apps.open_gemini_web.assert_called_once()
        self.finish()
        self.assertEqual(self.apps.stop.call_args_list,
                         [call(self.handles[method]) for method, _, _ in TARGETS.values()])
        self.apps.open_browser.assert_not_called()

    def test_closed_window_is_released_and_can_be_reopened(self):
        handle = self.handles["launch_antigravity"]
        handle.is_running.return_value = False
        self.session.start(self.account, self.sub, "antigravity")
        self.wait("app")
        self.session.request("refresh")
        self.assertEqual(self.wait("app_closed")["which"], "antigravity")
        self.apps.stop.assert_called_once_with(handle)
        handle.is_running.return_value = True
        self.session.request("antigravity")
        self.wait("recheck")
        self.wait("app")
        self.assertEqual(self.apps.launch_antigravity.call_count, 2)

    def test_gpt_app_uses_edge_policy_and_releases_only_its_job_on_audit_failure(self):
        handle = self.handles["open_gpt_app"]
        handle.audit = Mock(side_effect=DesktopError("测试：连接未经授权的回环端口"))
        self.session.start(self.account, self.sub, "gpt_app")
        self.assertEqual(self.wait("app")["which"], "gpt_app")
        self.wait("failed")
        self.wait("ended")
        self.edge_policy.assert_called_once_with()
        self.chrome_policy.assert_not_called()
        handle.audit.assert_called_once_with(self.core.port)
        self.apps.stop.assert_called_once_with(handle)

    def test_native_jobs_reaudit_without_blocking_ipc_or_other_jobs(self):
        clock = self.enterContext(patch("claude_net.session.time"))
        clock.monotonic.return_value = 100
        connections = self.enterContext(patch("psutil.net_connections"))
        def peer(pid, ip):
            return SimpleNamespace(pid=pid, raddr=SimpleNamespace(ip=ip, port=4567),
                                   status="ESTABLISHED", family=socket.AF_INET)
        for target, launcher, kind in (("desktop","launch","claude"),
                                       ("antigravity","launch_antigravity","antigravity")):
            with self.subTest(target=target):
                handle = ManagedApp(None, None, 11, None, kind, self.base)
                handle._pids = Mock(return_value={11, 12})
                handle._close = Mock()
                self.handles[launcher] = handle
                connections.return_value = [peer(12,"127.0.0.1"), peer(33,"192.0.2.1")]
                self.session.start(self.account, self.sub, target)
                generation = self.wait("verified")["generation"]
                self.wait("app")
                self.session.request("refresh")
                sample = self.wait("sockets")
                self.assertEqual((sample["generation"],sample["stamp"]), (generation,100))
                clock.monotonic.return_value = 106
                self.session.request("refresh")
                self.assertEqual(self.wait("socket_tick"), dict(stamp=106, generation=generation))
                handle._close.assert_not_called()
                connections.return_value = [peer(12,"192.168.1.2")]
                clock.monotonic.return_value = 112
                self.session.request("refresh")
                self.assertIn("非回环",self.wait("failed")["message"])
                self.wait("ended")
                handle._close.assert_called_once_with(False)
                self.apps.stop.assert_called_with(handle)
                clock.monotonic.return_value = 100
        self.edge_policy.assert_not_called()
        self.chrome_policy.assert_not_called()

    def test_audit_shutdown_failure_waits_for_explicit_retry(self):
        handle = self.handles["launch"]
        handle.audit = Mock(side_effect=DesktopStopError("private"))
        self.session.start(self.account, self.sub, "desktop")
        self.wait("app")
        self.session.request("refresh")
        self.assertNotIn("private", self.wait("stop_failed")["message"])
        self.assertTrue(self.session.stop_failed)
        self.apps.stop.assert_not_called()
        self.core.stop.assert_called_once()
        with self.assertRaises(ValueError):
            self.session.start(self.account, self.sub)
        self.session.request("stop")
        self.wait("ended")
        self.apps.stop.assert_called_once_with(handle)

    def test_unsupported_antigravity_has_no_browser_fallback(self):
        self.apps.launch_antigravity.side_effect = DesktopError("客户端不可用")
        self.session.start(self.account, self.sub, "antigravity")
        self.assertEqual(self.wait("app_error")["message"], "客户端不可用")
        self.apps.open_gemini_web.assert_not_called()
        self.apps.open_browser.assert_not_called()
        self.session.request("gemini_web")
        self.wait("recheck")
        self.assertEqual(self.wait("app")["which"], "gemini_web")

    def test_public_peer_stops_the_whole_session(self):
        self.sample.return_value = {"status": "public_peer"}
        self.session.start(self.account, self.sub, "antigravity")
        self.wait("app")
        self.session.request("refresh")
        self.wait("failed")
        self.wait("ended")
        self.apps.stop.assert_called_once_with(self.handles["launch_antigravity"])
        self.core.stop.assert_called_once()

    def test_browser_rejects_another_loopback_proxy_while_running(self):
        self.handles["open_gemini_web"].audit = Mock(side_effect=DesktopError("专用代理以外的回环端口"))
        self.session.start(self.account, self.sub, "gemini_web")
        self.wait("app")
        self.session.request("refresh")
        self.assertIn("专用代理以外", self.wait("failed")["message"])
        self.wait("ended")
        self.apps.stop.assert_called_once_with(self.handles["open_gemini_web"])
        self.core.stop.assert_called_once()

    def test_new_edge_policy_aborts_a_running_web_session(self):
        with patch("claude_net.desktop.check_edge_proxy_policy", side_effect=DesktopError("新策略")):
            self.session.start(self.account, self.sub, "browser")
            self.wait("app")
            self.session.request("refresh")
            self.assertEqual(self.wait("failed")["message"],"新策略")
            self.wait("ended")
        self.apps.stop.assert_called_once_with(self.handles["open_browser"])
        self.core.stop.assert_called_once()

    def test_new_chrome_policy_stops_each_chrome_target_without_switching_to_edge(self):
        # Refresh wakes the worker but its connection audit is on a five-second clock.
        clock = self.enterContext(patch("claude_net.session.time"))
        clock.monotonic.return_value = 100
        for target in ("chrome", "gemini_chrome"):
            with self.subTest(target=target):
                launcher = TARGETS[target][0]
                self.chrome_policy.side_effect = None
                self.session.start(self.account, self.sub, target)
                self.assertEqual(self.wait("app")["which"], target)
                self.session.request("refresh")
                self.assertIn(TARGETS[target][2], self.wait("sockets")["summary"])
                self.chrome_policy.side_effect = DesktopError("Chrome 代理策略冲突")
                clock.monotonic.return_value += 6
                self.session.request("refresh")
                self.assertEqual(self.wait("failed")["message"], "Chrome 代理策略冲突")
                self.wait("ended")
                self.apps.stop.assert_called_with(self.handles[launcher])
                self.edge_policy.assert_not_called()
        self.assertEqual(self.core.stop.call_count, 2)
        self.apps.open_browser.assert_not_called()
        self.apps.open_gemini_web.assert_not_called()

    def test_browser_launch_failure_never_substitutes_another_browser_or_account_directory(self):
        pairs = (("chrome", "open_chrome"), ("gemini_chrome", "open_gemini_chrome"),
                 ("browser", "open_browser"), ("gemini_web", "open_gemini_web"))
        for target, launcher in pairs:
            with self.subTest(target=target):
                for _, name in pairs:
                    getattr(self.apps, name).reset_mock()
                getattr(self.apps, launcher).side_effect = DesktopError("浏览器不可用")
                self.session.start(self.account, self.sub, target)
                self.assertEqual(self.wait("app_error")["message"], "浏览器不可用")
                self.finish()
                self.wait("ended")
                for _, name in pairs:
                    self.assertEqual(getattr(self.apps, name).call_count, int(name == launcher))
        self.apps.launch.assert_not_called()
        self.apps.open_webcheck.assert_not_called()

    def test_chrome_webrtc_uses_claude_chrome_directory_and_never_reuses_gemini(self):
        self.session.start(self.account, self.sub, "gemini_chrome")
        self.assertEqual(self.wait("app")["which"], "gemini_chrome")
        self.session.request("webrtc_chrome")
        self.wait("recheck")
        self.assertEqual(self.wait("app")["which"], "chrome")
        self.assertEqual(self.steps, ["verify", "open_gemini_chrome", "verify", "open_chrome"])
        self.apps.open_chrome.assert_called_once_with(
            self.base / "claude-chrome", self.core.port,
            url="https://browserleaks.com/webrtc", trusted_root=self.root)
        self.apps.open_gemini_chrome.assert_called_once_with(
            self.base / "gemini-chrome", self.core.port, trusted_root=self.root)
        self.session.request("webrtc_chrome")
        self.assertIn("browserleaks.com/webrtc", self.wait("app_error")["message"])
        self.assertEqual(self.core.verify.call_count, 2)
        self.apps.open_chrome.assert_called_once()
        self.apps.open_browser.assert_not_called()
        self.apps.open_gemini_web.assert_not_called()
        self.edge_policy.assert_not_called()

    def test_mismatch_prevents_new_window_and_stops_existing_window(self):
        self.session.start(self.account, self.sub, "gemini_web")
        self.wait("app")
        self.core.verify.side_effect = engine.ExitMismatch("8.8.8.8")
        self.session.request("antigravity")
        self.wait("failed")
        self.wait("ended")
        self.apps.launch_antigravity.assert_not_called()
        self.apps.stop.assert_called_once_with(self.handles["open_gemini_web"])
        self.core.stop.assert_called_once()

    def test_unknown_commands_are_rejected_without_dispatch(self):
        bad = ("gemini", "gemini_window", "gemini_fallback", "site", (), ("site",), ("site", True),
               ("site", 4), ("gemini", "url"), ("disconnect",), [], None)
        for target in bad:
            with self.subTest(target=target), self.assertRaises(ValueError):
                self.session.start(self.account, self.sub, target)
        self.factory.assert_not_called()
        self.session.start(self.account, self.sub)
        self.wait("verified")
        for target in bad:
            with self.subTest(target=target), self.assertRaises(ValueError):
                self.session.request(target)
        self.session.request("check")
        self.wait("recheck")
        self.assertEqual(self.steps, ["verify", "verify"])
        self.apps.open_browser.assert_not_called()

    def test_existing_desktop_browser_webrtc_and_site_routes(self):
        self.session.start(self.account, self.sub, "desktop")
        self.wait("app")
        self.apps.launch.assert_called_once_with(self.base / "desktop", self.core.port,
                                                 trusted_root=self.root)
        self.session.request("webrtc")
        self.wait("recheck")
        self.assertEqual(self.wait("app")["which"], "browser")
        self.apps.open_browser.assert_called_once_with(self.base / "browser", self.core.port,
            url="https://browserleaks.com/webrtc", trusted_root=self.root)
        self.session.request("browser")
        self.wait("log")
        self.apps.open_browser.assert_called_once()
        self.session.request(("site", 0))
        self.wait("recheck")
        self.assertEqual(self.wait("app")["which"], "site")
        self.apps.open_webcheck.assert_called_once_with(self.base, self.core.port, 0)


if __name__ == "__main__":
    unittest.main()
