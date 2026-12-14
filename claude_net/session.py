"""A single worker owns the core and the account's managed application windows."""
import queue
import threading
import time

from . import engine, desktop, observe
from .model import account_dir, candidates, fingerprint, profile_root
from .targets import BROWSER_HOSTS, TARGETS, WEB_BROWSERS


_APP_LABELS = {k:t.launch+(" · "+WEB_BROWSERS[k] if k in WEB_BROWSERS else "")
               for k,t in TARGETS.items()}
_APP_LABELS["site"] = "检测窗口"
_WEBRTC = {"webrtc":"browser", "webrtc_chrome":"chrome"}
_TARGETS = frozenset(TARGETS) | _WEBRTC.keys()
_ROUTE_FAILURES = {
    "chain": "没有前置通过整条家宽链路的验证。",
    "subscription": "没有订阅节点通过出口验证。",
    "residential": "家宽代理未通过出口验证。",
}


def _site_request(cmd):
    return (isinstance(cmd, tuple) and len(cmd) == 2 and cmd[0] == "site"
            and type(cmd[1]) is int and 0 <= cmd[1] <= 3)


def _valid_request(cmd):
    if isinstance(cmd, str):
        return cmd in _TARGETS or cmd in ("check", "verify", "refresh", "stop")
    return _site_request(cmd) or (
        isinstance(cmd, tuple) and len(cmd) == 3 and cmd[0] == "disconnect"
        and type(cmd[1]) is int and 0 < cmd[1] <= 65535
        and isinstance(cmd[2], str) and bool(cmd[2]))


class _PendingClose(Exception):
    """One release already failed. Do not silently retry it in finally."""
    def __init__(self, *, app=None, jobs=False, core=False):
        self.app,self.jobs,self.core=app,jobs,core


class Session:
    def __init__(self,emit, *, core=engine.Engine, locate=engine.find_core, apps=desktop, interval=60):
        self.emit=emit
        self.core=core
        self.locate=locate
        self.apps=apps
        self.interval=interval
        self.commands=queue.Queue()
        self.thread=None
        self.cancel=threading.Event()
        self._state=threading.RLock()
        self._active=False
        self._stop_failed=False
        self._retry=threading.Event()
        self._verified_core=None
        self._generation=0
        self._live_windows={}
        self._manual_pending=False
        self._bridge=None

    def _verified(self,generation):
        # Called under _state. Legacy callers bind to the current generation.
        return (self._active and not self.cancel.is_set() and self._verified_core is not None
                and (generation is None or (type(generation) is int and generation == self._generation)))

    def is_verified(self,generation,port):
        """Check a UI decision against the worker, including pending loss notifications."""
        with self._state:
            return (type(generation) is int and generation>0 and type(port) is int
                    and self._verified(generation) and self._verified_core.port==port)

    def window_snapshot(self,generation,port,key,instance):
        """Reject a stale dialog even before Qt receives the worker's close event."""
        with self._state:
            entry=self._live_windows.get(key)
            if not entry or entry[0] is not instance or not self.is_verified(generation,port):
                return False
        # Don't hold the session lock while querying the OS job.
        try:
            visible=entry[1].visible_windows()
            if not visible:return False
        except Exception:
            return False
        with self._state:
            return self._live_windows.get(key) is entry and self.is_verified(generation,port) and visible

    def share_browser(self,bridge,port,*,generation=None):
        with self._state:
            if self._bridge is not None and self._bridge is not bridge:
                raise ValueError("已有日常浏览器网关，拒绝重复授权。")
            core=self._verified_core
            if not self._verified(generation) or core.port!=port:
                raise ValueError("线路已变化，请重新检查出口。")
            bridge.grant(core)
            self._bridge=bridge

    def _withdraw(self):
        with self._state:
            self._verified_core=None
            self._live_windows.clear()
            self._manual_pending=False
            if self._bridge:
                self._bridge.revoke()
                self._bridge=None

    @property
    def active(self):
        with self._state:return self._active

    @property
    def stop_failed(self):
        with self._state:return self._stop_failed

    def start(self,account,subscription,action="verify"):
        with self._state:
            if self._active: raise ValueError("请先停止当前线路。")
            route=account.get("route","chain")
            if not isinstance(route,str) or route not in _ROUTE_FAILURES:
                raise ValueError("不支持的线路模式。")
            if not isinstance(action,str) or (action not in _TARGETS and action not in ("verify","check","probe_once")):
                raise ValueError("不支持的启动目标。")
            self.cancel.clear()
            self._retry.clear()
            self._stop_failed=False
            self.commands=queue.Queue()
            self.thread=threading.Thread(target=self._run,args=(account,subscription,action),daemon=True)
            self._active=True
            try:self.thread.start()
            except BaseException:
                self._active=False
                raise

    def stop(self):
        with self._state:
            self._withdraw()
            if not self._active:return
            if self._stop_failed:
                self._stop_failed=False
                self._retry.set()
            elif not self.cancel.is_set():
                self.cancel.set()
                self.commands.put("stop")

    def request(self,what,*,generation=None):
        with self._state:
            if not _valid_request(what):raise ValueError("不支持的会话命令。")
            if what == "stop":
                self.stop()
                return
            if not self._verified(generation):
                raise ValueError("请等待线路完成核验。")
            if isinstance(what, tuple) and what[0]=="disconnect" and what[1]!=self._verified_core.port:
                raise ValueError("线路已变化，请刷新连接。")
            if what in ("check", "verify"):
                if self._manual_pending:
                    return
                self._manual_pending = True
            self.commands.put((self._generation, what))

    def _run(self,a,sub,action):
        core=None
        handles={}
        pending=None
        has_verified = False
        sample_seq = 0
        def tell(event,**data):
            nonlocal sample_seq
            if event in ("lost", "failed"):
                self._withdraw()
            if event in ("verified", "recheck", "probe_complete", "lost", "failed"):
                if self.cancel.is_set():
                    return
                # Distinguish retries and rapid consecutive checks even within one second.
                sample_seq += 1
                data["sample_seq"] = sample_seq
            self.emit(event,data)

        def retire(key):
            with self._state:self._live_windows.pop(key,None)
            try:self.apps.stop(handles[key])
            except Exception:raise _PendingClose(app=key) from None
            del handles[key]

        def close_owned(previous=None):
            """Release every resource even if one fails. Keep failures for explicit retry."""
            nonlocal core
            self._withdraw()
            while True:
                jobs_failed=bool(previous and (previous.app is not None or previous.jobs))
                core_failed=bool(previous and previous.core)
                for key in list(handles):
                    if previous and key==previous.app:continue
                    try:retire(key)
                    except _PendingClose:jobs_failed=True
                if not jobs_failed:
                    try:
                        check=getattr(self.apps,"ensure_stopped",None)
                        if check is not None:check()
                    except Exception:jobs_failed=True
                if core is not None and not core_failed:
                    try:core.stop()
                    except Exception:core_failed=True
                    else:core=None
                if not jobs_failed and not core_failed:return
                with self._state:
                    self.cancel.set()
                    self._retry.clear()
                    self._stop_failed=True
                what="和".join(part for failed,part in ((jobs_failed,"受管窗口"),(core_failed,"专用内核")) if failed)
                tell("stop_failed",message=f"尚未确认{what}已完全关闭。请重试停止，暂不能切换账号或重启。")
                # A stop request made before the failure must not count as its retry.
                self._retry.wait()
                previous=None

        def app_key(cmd):
            return "site" if _site_request(cmd) else _WEBRTC.get(cmd,cmd)

        def already_open(cmd):
            key=app_key(cmd)
            if key not in handles or not handles[key].is_running():
                return False
            if cmd in _WEBRTC:
                tell("app_error",message="请在已打开的账号浏览器访问 https://browserleaks.com/webrtc 。")
            else:
                tell("log",message="窗口已在运行。")
            return True

        def app_action(cmd):
            nonlocal inspect_at,socket_summary
            if self.cancel.is_set(): return
            site=cmd[1] if _site_request(cmd) else None
            webrtc=cmd in _WEBRTC
            cmd=app_key(cmd)
            try:
                if cmd in handles:
                    retire(cmd)
                    tell("app_closed",which=cmd,generation=generation)
                path=account_dir(a)
                if cmd=="site":
                    h=self.apps.open_webcheck(path,core.port,site)
                elif cmd=="desktop":
                    h=self.apps.launch(path/"desktop",core.port,trusted_root=profile_root())
                elif cmd=="browser":
                    h=self.apps.open_browser(path/"browser",core.port,url="https://browserleaks.com/webrtc" if webrtc else None,trusted_root=profile_root())
                elif cmd in ("gemini_web","gemini_chrome","gpt_web","gpt_chrome","gpt_app"):
                    launch=getattr(self.apps,"open_"+cmd)
                    h=launch(path/TARGETS[cmd].leaf,core.port,trusted_root=profile_root())
                elif cmd=="chrome":
                    options={"url":"https://browserleaks.com/webrtc"} if webrtc else {}
                    h=self.apps.open_chrome(path/TARGETS[cmd].leaf,core.port,trusted_root=profile_root(),**options)
                elif cmd=="antigravity":
                    h=self.apps.launch_antigravity(path/"antigravity",core.port,trusted_root=profile_root())
                else:
                    raise ValueError("不支持的启动目标。")
                handles[cmd]=h
                instance=object()
                with self._state:
                    if not self._verified(generation):return
                    self._live_windows[cmd]=(instance,h)
                inspect_at=0
                socket_summary=None
                tell("app",which=cmd,generation=generation,instance=instance)
            except self.apps.DesktopError as e:
                if isinstance(e,getattr(self.apps,"DesktopStopError",())):
                    raise _PendingClose(jobs=True) from None
                tell("app_error",message=str(e))
        try:
            route=a.get("route","chain")
            expected=a["expected"]
            landing=a["residential"]
            if route=="residential" and (sub is not None or a.get("sub") or a.get("front")):
                raise ValueError("家宽模式不能绑定订阅或前置节点。")
            if (route=="subscription") != (landing is None):
                raise ValueError("线路模式与家宽配置不匹配。")
            # A standalone residential proxy has exactly one route and no
            # subscription. Never look up or rank subscription nodes for it.
            nodes=[None] if route=="residential" else candidates(a,sub)
            if route!="residential" and any(n is None for n in nodes):
                raise ValueError("候选节点与当前线路模式不匹配。")
            options={"blocked":a["blocked"]} if a.get("blocked") else {}
            if route!="chain":
                options["route"]=route

            def verify_exit():
                # Keep the first confirmed subscription IP for this worker only,
                # including across Engine replacements and candidate changes.
                nonlocal expected
                result=core.verify()
                if len(set(result.get("probes", []))) < 2:
                    raise engine.EngineError("出口核验需要两个独立探测点。")
                if route=="subscription" and expected=="":
                    expected=result["ip"]
                elif result["ip"]!=expected:
                    raise engine.ExitMismatch(result["ip"])
                return result

            exe=self.locate()
            # On recovery do not relaunch closed windows without a user action.
            while not self.cancel.is_set():
                attempted_probe = False
                for i,n in enumerate(nodes,1):
                    if self.cancel.is_set(): return
                    tell("try",i=i,total=len(nodes))
                    try:
                        core=self.core(exe,n,landing,expected,**options)
                        core.start()
                        if self.cancel.is_set(): return
                        attempted_probe = True
                        evidence=verify_exit()
                    except engine.EngineStopError:
                        raise _PendingClose(core=True) from None
                    except engine.ExitMismatch:
                        raise
                    except engine.EngineError as e:
                        close_owned()
                        if self.cancel.is_set():return
                        tell("attempt_failed",message=str(e))
                        continue
                    if self.cancel.is_set(): return
                    has_verified = True
                    if action == "probe_once":
                        # One-off checks never publish a live port or enter the app loop.
                        tell("probe_complete",latency_ms=evidence.get("latency_ms"))
                        return
                    chosen=n
                    with self._state:
                        if self.cancel.is_set():return
                        self._verified_core=core
                        self._generation += 1
                        generation=self._generation
                    tell("verified",front=n["name"] if n is not None else "",
                         fp=fingerprint(n) if n is not None else "",
                         ip=evidence["ip"],probes=evidence["probes"],port=core.port,
                         generation=generation,latency_ms=evidence.get("latency_ms"))
                    break
                else:
                    tell("failed",message=_ROUTE_FAILURES[route] if attempted_probe else "临时内核未能启动，请检查本机代理组件。",
                         check_result="failed" if attempted_probe else "interrupted")
                    return
                inspect_at=0
                if action in _TARGETS: app_action(action)
                action="verify"
                next_check=time.monotonic()+self.interval
                next_stats=0
                socket_summary=""
                while not self.cancel.is_set():
                    try: item=self.commands.get(timeout=min(1,max(.02,next_check-time.monotonic())))
                    except queue.Empty: item=None
                    if item=="stop" or self.cancel.is_set(): return
                    cmd=None
                    if item is not None:
                        queued_generation,cmd=item
                        with self._state:
                            if self._verified_core is not core or not self._verified(queued_generation):
                                continue
                    manual = cmd in ("check", "verify")
                    try:
                        if not core.alive(): raise engine.EngineError("本次使用的代理内核已退出。")
                        if self.cancel.is_set(): return
                        if isinstance(cmd,tuple) and cmd[0]=="disconnect":
                            try:
                                if cmd[1]==core.port:
                                    core.close_connection(cmd[2])
                                    tell("log",message="已断开所选连接。")
                            except engine.EngineError:
                                tell("log",message="所选连接已结束或当前无法关闭。")
                            next_stats=0
                        if hasattr(core,"snapshot") and (time.monotonic()>=next_stats or cmd=="refresh"):
                            try:
                                metrics=core.snapshot()
                                tell("snapshot",payload=metrics,stamp=time.monotonic(),port=core.port,
                                     generation=generation)
                            except engine.EngineError:
                                tell("snapshot_unavailable",port=core.port,generation=generation)
                            next_stats=time.monotonic()+2
                        if self.cancel.is_set(): return
                        launch_request=_site_request(cmd) or (isinstance(cmd,str) and cmd in _TARGETS)
                        if launch_request and already_open(cmd):
                            launch_request=False
                        if manual or launch_request or time.monotonic()>=next_check:
                            info=verify_exit()
                            if self.cancel.is_set(): return
                            if manual:
                                with self._state:
                                    self._manual_pending = False
                            tell("recheck",probes=info["probes"],ip=info["ip"],manual=manual,
                                 launch=launch_request,generation=generation,
                                 latency_ms=info.get("latency_ms"))
                            next_check=time.monotonic()+self.interval
                        if launch_request: app_action(cmd)
                        if handles and time.monotonic()>=inspect_at:
                            inspect_at=time.monotonic()+5
                            lines=[]
                            for key,handle in list(handles.items()):
                                if not handle.is_running():
                                    retire(key);tell("app_closed",which=key,generation=generation);continue
                                if key in BROWSER_HOSTS:
                                    if BROWSER_HOSTS[key]=="Chrome":desktop.check_chrome_proxy_policy()
                                    else:desktop.check_edge_proxy_policy()
                                # ManagedApp.audit preserves native loopback IPC and only
                                # closes the Job owned by this handle.
                                if key in TARGETS and hasattr(handle,"audit"):
                                    try:handle.audit(core.port)
                                    except getattr(self.apps,"DesktopStopError",desktop.DesktopStopError):
                                        raise _PendingClose(app=key) from None
                                snap=observe.sample(handle.pids,core.port)
                                lines.append(_APP_LABELS[key]+" · "+observe.STATUS_LABELS[snap["status"]])
                                if snap["status"]=="public_peer":
                                    tell("failed",message="采样发现受管进程另有公网连接，正在停止本次会话。")
                                    return
                            summary=" / ".join(lines) or "未采样"
                            stamp=time.monotonic()
                            if summary!=socket_summary:
                                tell("sockets",summary=summary,stamp=stamp,generation=generation)
                                socket_summary=summary
                            else:
                                tell("socket_tick",stamp=stamp,generation=generation)
                    except engine.EngineStopError:
                        raise _PendingClose(core=True) from None
                    except engine.ExitMismatch:
                        raise
                    except engine.EngineError as e:
                        tell("lost",message=str(e))
                        close_owned()
                        if self.cancel.is_set():return
                        nodes=[n for n in nodes if n is not chosen]+[chosen]
                        break
        except _PendingClose as e:
            pending=e
        except engine.ExitMismatch as e:
            tell("failed",message=str(e), observed=e.observed, check_result="mismatch")
        except (ValueError,engine.EngineError,self.apps.DesktopError) as e:
            tell("failed",message=str(e),check_result=None if has_verified else "interrupted")
        except Exception:
            tell("failed",message="本次操作未完成。请检查组件和账号配置。",
                 check_result=None if has_verified else "interrupted")
        finally:
            close_owned(pending)
            with self._state:
                self._stop_failed=False
                self._active=False
                tell("ended")
