"""macOS launch, profile lock and process ownership for managed browser windows."""
from __future__ import annotations

import ctypes as ct
import fcntl
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile
import time

import psutil

from . import desktop
from .desktop import DesktopError, DesktopStopError
from .mac_native import _bind as _api, _cf, _ptr, _release, _string

# Only stable, vendor-signed applications. Never use Launch Services: it can
# forward a URL to the user's ordinary browser and discard our command line.
_BROWSERS = {
    "Chrome": ("Google Chrome", "com.google.Chrome", "EQHXZ8M8AV"),
    "Edge": ("Microsoft Edge", "com.microsoft.edgemac", "UBF8T346G9"),
}


def executable(browser):
    name = _BROWSERS[browser][0]
    for folder in (Path("/Applications"), Path.home() / "Applications"):
        path = folder / (name + ".app") / "Contents" / "MacOS" / name
        if path.is_file() and os.access(path, os.X_OK) and path.resolve() == path:
            return path
    raise DesktopError(f"未找到 {name}，请先在「应用程序」中安装，或手动切换网页入口。")


def _verify(exe, browser):
    _, bundle, team = _BROWSERS[browser]
    requirement = (f'anchor apple generic and identifier "{bundle}" '
                   f'and certificate leaf[subject.OU] = "{team}"')
    try:
        subprocess.run(["/usr/bin/codesign", "--verify", "-R=" + requirement, str(exe.parents[2])],
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=15, check=True)
    except (OSError, subprocess.SubprocessError):
        raise DesktopError(f"无法核实 {browser} 的应用签名和发布者，请检查官方安装包。") from None


def chromium_marker(link, live):
    """Chromium encodes its single-instance metadata as top-level symlinks.

    Check the string value only. Never follow the socket or any of these links.
    """
    target = os.readlink(link)
    if link.name == "SingletonCookie":
        return bool(re.fullmatch(r"[0-9]{1,20}", target))
    if link.name == "RunningChromeVersion":
        return bool(re.fullmatch(r"[0-9.]+(?::[0-9]+)?", target))
    if link.name == "SingletonLock" and re.fullmatch(r"[^/]+-[1-9][0-9]{0,9}", target):
        pid = int(target.rsplit("-", 1)[1])
        if pid > 2**31 - 1:
            return False
        if not live and psutil.pid_exists(pid):
            raise DesktopError("此专属目录已有浏览器在运行，请先退出该窗口。")
        return True
    if link.name == "SingletonSocket":
        tmp = Path(os.confstr(65537))  # _CS_DARWIN_USER_TEMP_DIR
        socket = Path(target)
        base = socket.parent.parent
        private = base.parent == Path("/private/tmp") and re.fullmatch(r"ainet-[a-z0-9_]{8}", base.name)
        return (socket.name == "SingletonSocket" and (private or base in (tmp, tmp.resolve()))
                and re.fullmatch(r"[A-Za-z0-9_.-]{4,100}", socket.parent.name) is not None)
    return False


_forced = _api(_cf, "CFPreferencesAppValueIsForced", ct.c_bool, _ptr, _ptr)


def check_policy(browser, policies):
    """Check effective mandatory preferences, including managed user settings."""
    domain = _string(None, _BROWSERS[browser][1].encode(), 0x08000100)  # UTF-8
    if not domain:
        raise DesktopError(f"无法核对 {browser} 的系统策略。")
    try:
        for name in policies:
            key = _string(None, name.encode(), 0x08000100)
            if not key:
                raise DesktopError(f"无法核对 {browser} 的系统策略。")
            try:
                if _forced(key, domain):
                    what = "资料目录" if name == "UserDataDir" else "代理"
                    raise DesktopError(f"{browser} 的{what}策略可能覆盖账号设置，已取消受管网页启动。")
            finally:
                _release(key)
    finally:
        _release(domain)


def _windows(pids):
    """Read only visible top-level window numbers and owners, never titles."""
    cg = ct.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    copy = _api(cg, "CGWindowListCopyWindowInfo", _ptr, ct.c_uint32, ct.c_uint32)
    count = _api(_cf, "CFArrayGetCount", ct.c_long, _ptr)
    item = _api(_cf, "CFArrayGetValueAtIndex", _ptr, _ptr, ct.c_long)
    value = _api(_cf, "CFDictionaryGetValue", _ptr, _ptr, _ptr)
    number = _api(_cf, "CFNumberGetValue", ct.c_bool, _ptr, ct.c_long, _ptr)
    keys = {k: _ptr.in_dll(cg, "kCGWindow" + k) for k in ("Layer", "OwnerPID", "Number")}

    def integer(window, key):
        ref = value(window, keys[key])
        result = ct.c_int()
        if ref and number(ref, 9, ct.byref(result)):  # kCFNumberIntType
            return result.value
        return None

    visible = set()
    windows = copy(1 | 16, 0)  # on-screen only, exclude desktop elements
    if windows:
        try:
            for i in range(count(windows)):
                window = item(windows, i)
                if integer(window, "Layer") == 0:
                    pid = integer(window, "OwnerPID")
                    if pid in pids and (wid := integer(window, "Number")):
                        visible.add((pid, wid))
        finally:
            _release(windows)
    return frozenset(visible)


_list_pids = _api(ct.CDLL("/usr/lib/libproc.dylib"), "proc_listpids",
                  ct.c_int, ct.c_uint32, ct.c_uint32, _ptr, ct.c_int)


def _group_members(pgid):
    for size in (128, 1024, 16384):
        pids = (ct.c_int * size)()
        length = _list_pids(2, pgid, pids, ct.sizeof(pids))  # PROC_PGRP_ONLY
        if 0 < length < ct.sizeof(pids):
            return {pid for pid in pids[:length // ct.sizeof(ct.c_int)] if pid > 0}
    raise DesktopError("无法核实浏览器进程组。")


# A pipe held only by the manager closes on a crash as well. This companion
# stays in our new process group, so the group ID cannot be reused underneath
# it. The script is constant and receives no paths or user-controlled input.
_WATCH = """
trap '' TERM HUP INT
read -r line
kill -TERM 0
/bin/sleep 2
kill -KILL 0
"""


class MacApp(desktop.ManagedApp):
    def __init__(self, process, lock, kind, path, temp):
        super().__init__(None, process, process.pid, lock, kind, path)
        self._temp = temp
        self._watch = None
        self._members = {}

    def _anchored(self):
        return ((self._watch is not None and self._watch.poll() is None)
                or self._process.poll() is None)

    def _pids(self):
        if self._process is None:
            return set()
        try:
            # Remember children which create their own process groups. psutil's
            # Process objects check creation time before sending any signal.
            if self._anchored():
                ids = _group_members(self.pid)
                if self._watch is not None:
                    ids.discard(self._watch.pid)
                for pid in ids:
                    try:
                        if pid not in self._members:
                            self._members[pid] = psutil.Process(pid)
                    except psutil.NoSuchProcess:
                        continue
                if self._process.poll() is None and self.pid in self._members:
                    try:
                        for child in self._members[self.pid].children(recursive=True):
                            self._members[child.pid] = child
                    except psutil.NoSuchProcess:
                        pass
            for pid, proc in tuple(self._members.items()):
                try:
                    if proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE:
                        continue
                except psutil.NoSuchProcess:
                    pass
                del self._members[pid]
            return set(self._members)
        except (psutil.Error, OSError):
            raise DesktopError("无法核实本次浏览器进程。") from None

    def is_running(self):
        with desktop._LOCK:
            return (self._process is not None and self._process.poll() is None
                    and self._watch is not None and self._watch.poll() is None)

    def _connections(self, pids):
        for pid in pids:
            try:
                proc = self._members[pid]
                rows = proc.net_connections(kind="tcp")
                if proc.is_running():
                    for row in rows:
                        yield pid, row
            except psutil.NoSuchProcess:
                continue
            except (psutil.Error, OSError):
                raise DesktopError("无法读取受管进程的网络连接，已停止本次启动。") from None

    def visible_windows(self):
        if not desktop._LOCK.acquire(blocking=False):
            return frozenset()
        try:
            return _windows(self._pids()) if self.is_running() else frozenset()
        finally:
            desktop._LOCK.release()

    def _close(self, graceful):
        if self._process is None:
            return
        self._stop_pending = True
        try:
            try:
                self._pids()
            except DesktopError:
                # An unavailable process table must not prevent group teardown.
                graceful = False
            if graceful and self._process.poll() is None:
                self._process.terminate()
                try:
                    self._process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    pass
            if self._anchored():
                try:
                    os.killpg(self.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            if self._watch is not None:
                self._watch.stdin.close()
                self._watch.wait(timeout=3)
            self._process.wait(timeout=3)
            for proc in self._members.values():
                try:
                    proc.kill()
                except psutil.NoSuchProcess:
                    pass
            deadline = time.monotonic() + 4
            while self._pids():
                if time.monotonic() >= deadline:
                    raise TimeoutError
                time.sleep(.04)
        except Exception:
            raise DesktopStopError("无法确认受管进程组已经全部退出，请重新停止后再切换账号。") from None
        os.close(self._mutex)
        self._temp.cleanup()
        self._process = self._watch = self._mutex = None
        self._stop_pending = False
        desktop._OPEN.discard(self)


def spawn(exe, args, env, kind, path):
    if kind in desktop._WEB_KINDS:
        _verify(exe, "Chrome" if kind in desktop._CHROME_KINDS else "Edge")
    elif kind != "check":
        raise DesktopError("macOS 暂不支持此桌面应用，请使用网页入口。")
    lock = app = temp = None
    try:
        lock = os.open(path / desktop._MARK, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise DesktopError("该账户资料已有管理器正在使用。") from None
        if desktop._status(path, path.parents[1], kind) != "已绑定":
            raise DesktopError("浏览器资料归属发生变化。")
        # A socket path below ~/Library/Application Support/... exceeds the
        # Darwin Unix socket path limit. Use a private short-lived directory.
        temp = tempfile.TemporaryDirectory(prefix="ainet-", dir="/private/tmp", ignore_cleanup_errors=True)
        env = dict(env, TMPDIR=temp.name, TEMP=temp.name, TMP=temp.name)
        process = subprocess.Popen([str(exe), *args], env=env, cwd=str(exe.parent),
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, process_group=0)
        app = MacApp(process, lock, kind, path, temp)
        desktop._OPEN.add(app)
        app._watch = subprocess.Popen(["/bin/sh", "-c", _WATCH], env={"PATH": "/usr/bin:/bin"},
                                      stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL, process_group=process.pid)
        return app
    except BaseException as error:
        if app is not None:
            app._close(False)
        elif lock is not None:
            os.close(lock)
            if temp is not None:
                temp.cleanup()
        if isinstance(error, (OSError, subprocess.SubprocessError)):
            raise DesktopError("未能创建独立的浏览器进程组，已取消本次启动。") from None
        raise
