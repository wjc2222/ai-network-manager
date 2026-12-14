"""Forced shutdown failures must never permit a second account or a second core."""
import queue
import subprocess
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock, patch

from claude_net import engine
from claude_net.desktop import DesktopError, DesktopStopError
from claude_net.session import Session


class _App:
    def __init__(self, name):
        self.name = name
        self.running = True
        self.failures = 0
        self.calls = 0

    def is_running(self):
        return self.running

    def pids(self):
        return set()


class _Apps:
    DesktopError = DesktopError
    DesktopStopError = DesktopStopError

    def __init__(self, log):
        self.log = log
        self.handles = {}
        self.fail_launch = False
        self.orphans = 0
        self.stopping = threading.Event()
        self.allow_close = threading.Event()
        self.allow_close.set()

    def launch(self, *args, **kw):
        if self.fail_launch:
            raise DesktopStopError("private launch details")
        self.handles["desktop"] = _App("desktop")
        return self.handles["desktop"]

    def open_browser(self, *args, **kw):
        self.handles["browser"] = _App("browser")
        return self.handles["browser"]

    def stop(self, app):
        self.stopping.set()
        if not self.allow_close.wait(3):
            raise AssertionError("test timed out")
        self.log.append("stop-" + app.name)
        app.calls += 1
        if app.failures:
            app.failures -= 1
            raise DesktopStopError("private user details")
        app.running = False

    def ensure_stopped(self):
        self.log.append("jobs-checked")
        if self.orphans:
            self.orphans -= 1
            raise DesktopStopError("private job details")
        if any(h.running for h in self.handles.values()):
            raise DesktopStopError("unexpected live job")


class _Core:
    port = 21451

    def __init__(self, owner):
        self.owner = owner
        self.running = False
        self.failures = self.calls = 0
        self.dead = False

    def start(self):
        if any(other.running for other in self.owner.instances if other is not self):
            self.owner.overlap = True
        self.running = True
        self.owner.events.append("core-start")
        if self.owner.broken_start:
            raise engine.EngineStopError("private startup details")
        return self.port

    def stop(self):
        self.calls += 1
        self.owner.events.append("core-stop")
        if self.failures:
            self.failures -= 1
            raise engine.EngineStopError("private teardown details")
        self.running = False

    def alive(self):
        return self.running and not self.dead

    def verify(self):
        if self.owner.reject_first and len(self.owner.instances) == 1:
            self.failures = 1
            raise engine.EngineError("rejected candidate")
        return {"ip":"8.8.8.8","probes":["a","b"]}


class SessionIsolation(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.q = queue.Queue()
        self.instances = []
        self.reject_first = self.broken_start = self.overlap = False
        self.apps = _Apps(self.events)
        self.account = {"id":"a"*32, "expected":"8.8.8.8", "residential":{}}
        self.sub = {"nodes":[{"name":"a","port":1},{"name":"b","port":2}]}

        def create(*args, **kwargs):
            self.instances.append(_Core(self))
            return self.instances[-1]

        def emit(event, data):
            self.events.append(event)
            self.q.put((event, data))

        self.session = Session(emit, core=create, locate=lambda:"test", apps=self.apps)
        self.addCleanup(self.release)

    def release(self):
        self.apps.allow_close.set()
        self.apps.orphans = 0
        for app in self.apps.handles.values(): app.failures = 0
        for core in self.instances: core.failures = 0
        for _ in range(10):
            if not self.session.active: break
            self.session.stop()
            self.session.thread.join(.15)
        self.assertFalse(self.session.active)

    def test_mismatch_rejects_launch_and_never_switches_to_plain_front(self):
        with patch.object(_Core,"verify",side_effect=engine.ExitMismatch("9.9.9.9")):
            self.session.start(self.account,self.sub,"desktop")
            result=self.wait("failed")
            self.wait("ended")
        self.assertNotIn("9.9.9.9",result["message"])
        self.assertEqual(result["observed"],"9.9.9.9")
        self.assertFalse(self.apps.handles)
        self.assertEqual(len(self.instances),1)
        self.assertFalse(self.instances[0].running)

    def test_live_mismatch_closes_windows_and_core(self):
        self.session.start(self.account,self.sub,"desktop")
        self.wait("app")
        with patch.object(_Core,"verify",side_effect=engine.ExitMismatch("9.9.9.9")):
            self.session.request("check")
            self.wait("failed");self.wait("ended")
        self.assertFalse(self.apps.handles["desktop"].running)
        self.assertFalse(self.instances[0].running)

    def wait(self, event):
        for _ in range(30):
            key, data = self.q.get(timeout=3)
            if key == event: return data
            if key == "ended": self.fail(f"ended before {event}")
        self.fail(event)

    def assert_locked(self):
        message = self.wait("stop_failed")["message"]
        self.assertNotIn("private",message)
        self.assertTrue(self.session.active)
        self.assertTrue(self.session.stop_failed)
        self.assertNotIn("ended",self.events)
        with self.assertRaises(ValueError): self.session.start(self.account,self.sub)
        with self.assertRaises(ValueError): self.session.request("desktop")
        self.assertEqual(len(self.instances),1)

    def finish(self):
        self.session.stop()
        self.wait("ended")
        self.session.thread.join(2)
        self.assertFalse(self.session.active)
        self.assertFalse(self.session.stop_failed)
        self.assertEqual(self.events.count("ended"),1)
        self.assertFalse(any(c.running for c in self.instances))
        self.assertFalse(self.overlap)

    def test_multiple_windows_and_core_failure_require_explicit_retry(self):
        self.session.start(self.account,self.sub,"desktop")
        self.wait("app")
        self.session.request("browser")
        self.wait("app")
        app = self.apps.handles["desktop"]
        app.failures = 2
        self.instances[0].failures = 1
        self.session.stop()
        self.assert_locked()
        self.assertEqual(app.calls,1)
        self.assertFalse(self.apps.handles["browser"].running)
        self.session.stop()
        self.assert_locked()
        self.assertEqual(app.calls,2)
        self.finish()
        self.assertEqual(app.calls,3)
        self.assertEqual(self.apps.handles["browser"].calls,1)
        self.assertEqual(self.instances[0].calls,2)
        self.assertLess(self.events.index("jobs-checked"),self.events.index("ended"))

    def test_inflight_close_is_not_a_retry_or_a_new_account(self):
        self.session.start(self.account,self.sub,"desktop")
        self.wait("app")
        self.apps.allow_close.clear()
        self.apps.handles["desktop"].failures = 1
        self.session.stop()
        self.assertTrue(self.apps.stopping.wait(2))
        self.session.stop()
        self.assertTrue(self.session.active)
        self.assertNotIn("ended",self.events)
        self.assertTrue(self.instances[0].running)
        self.apps.allow_close.set()
        self.assert_locked()
        self.finish()

    def test_partial_launch_without_returned_handle_requires_job_check(self):
        self.apps.fail_launch = True
        self.apps.orphans = 1
        self.session.start(self.account,self.sub,"desktop")
        self.assert_locked()
        self.assertFalse(self.instances[0].running)
        self.assertEqual(self.apps.orphans,1)
        self.session.stop()
        self.assert_locked()
        self.finish()

    def test_rejected_candidate_stop_failure_never_starts_fallback(self):
        self.reject_first = True
        self.session.start(self.account,self.sub)
        self.assert_locked()
        self.finish()
        self.assertEqual(len(self.instances),1)
        self.assertNotIn("verified",self.events)

    def test_failed_auto_recovery_must_not_overlap(self):
        self.session.start(self.account,self.sub)
        self.wait("verified")
        self.instances[0].failures = 1
        self.instances[0].dead = True
        self.session.request("check")
        self.wait("lost")
        self.assert_locked()
        self.finish()
        self.assertEqual(len(self.instances),1)

    def test_start_already_reported_unconfirmed_exit(self):
        self.broken_start = True
        self.session.start(self.account,self.sub)
        self.assert_locked()
        self.assertEqual(self.instances[0].calls,0)
        self.finish()

    def test_one_worker_per_session_under_simultaneous_start(self):
        def run(_):
            try:self.session.start(self.account,self.sub)
            except ValueError:return False
            return True
        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(run,range(16))),1)
        self.wait("verified")
        self.finish()

    def test_successful_watchdog_teardown_precedes_new_core(self):
        self.session.start(self.account,self.sub,"desktop")
        self.wait("app")
        self.instances[0].dead = True
        self.session.request("check")
        self.wait("lost")
        self.wait("verified")
        self.assertEqual(len(self.instances),2)
        first,second=(i for i,e in enumerate(self.events) if e=="core-start")
        self.assertLess(first,self.events.index("stop-desktop"))
        self.assertLess(self.events.index("stop-desktop"),self.events.index("jobs-checked"))
        self.assertLess(self.events.index("jobs-checked"),self.events.index("core-stop"))
        self.assertLess(self.events.index("core-stop"),second)
        self.finish()


class EngineShutdown(unittest.TestCase):
    def setUp(self):
        self.core = object.__new__(engine.Engine)
        self.core._lock=threading.RLock()
        self.core._stopping=False
        self.core._job=Mock()
        self.core._home=Mock()
        self.core._proc=Mock()
        self.core._proc.pid=12345
        self.core._proc.stdin=None
        self.core._proc.poll.return_value=0
        self.core.port,self.core._control=2345,4567
        self.core._secret="fixture"

    def test_timeout_retains_process_handle_and_blocks_start(self):
        proc=self.core._proc
        proc.wait.side_effect=subprocess.TimeoutExpired("sensitive details",8)
        with self.assertRaises(engine.EngineStopError) as caught: self.core.stop()
        self.assertNotIn("sensitive",str(caught.exception))
        self.assertIs(self.core._proc,proc)
        self.assertFalse(self.core.alive())
        with self.assertRaises(engine.EngineStopError):self.core.start()
        proc.wait.side_effect=None
        with patch.object(engine,"_owns_listener",return_value=False):
            self.core.stop()
            self.core.stop()
        self.assertIsNone(self.core._proc)
        self.assertIsNone(self.core._home)

    def test_unreleased_controller_blocks_stop_until_verified(self):
        with patch.object(engine,"_owns_listener",side_effect=lambda pid,p,**kw:p==4567),\
             patch.object(engine.time,"sleep"):
            with self.assertRaises(engine.EngineStopError): self.core.stop()
        self.assertIsNotNone(self.core._proc)
        self.assertEqual(self.core._control,4567)
        with patch.object(engine,"_owns_listener",return_value=False):
            self.core.stop()
        self.assertEqual(self.core._control,0)


if __name__ == "__main__":
    unittest.main()
