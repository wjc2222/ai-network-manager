"""Explicit, in-memory node latency checks, independent of account routes."""
from copy import deepcopy
import http.client
import socket
import ssl
import threading
import time

from . import engine
from .model import fingerprint
from .proxy_pages import PendingCore


HOST = engine.DELAY_HOST
_TIMEOUT = 5


def _https_delay(core, cancel):
    """Time CONNECT through receipt of a TLS-verified 204, excluding core startup."""
    if cancel.is_set() or not core.alive():
        return None
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs(ssl.Purpose.SERVER_AUTH)
    conn = http.client.HTTPSConnection("127.0.0.1", core.port, timeout=_TIMEOUT, context=context)
    conn.set_tunnel(HOST, 443)
    conn.auto_open = 0
    finished = threading.Event()
    deadline = time.monotonic() + _TIMEOUT

    def interrupt():
        # A stalled CONNECT or slow response must not block the rest of a batch.
        while not finished.wait(.08):
            if cancel.is_set() or time.monotonic() >= deadline:
                sock = conn.sock
                if sock is not None:
                    try:
                        sock.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                return

    watcher = threading.Thread(target=interrupt, daemon=True)
    watcher.start()
    try:
        if cancel.is_set() or not core.alive():
            return None
        start = time.perf_counter()
        conn.connect()
        if cancel.is_set() or not core.alive() or time.monotonic() >= deadline:
            return None
        conn.request("GET", "/generate_204", headers={"Host": HOST, "Connection": "close",
                                                     "Cache-Control": "no-cache"})
        with conn.getresponse() as response:
            elapsed = time.perf_counter() - start
            if (response.status == 204 and not cancel.is_set() and time.monotonic() < deadline
                    and core.alive()):
                return max(1, round(elapsed * 1000))
    finally:
        finished.set()
        conn.close()
        watcher.join(timeout=.3)
    return None


def measure_node(node, cancel):
    """Own a single supervised core. Never expose the raw transport exception."""
    if cancel.is_set():
        return None
    core = None
    try:
        core = engine.Engine._for_delay(engine.find_core(), node)
        if not cancel.is_set():
            core.start()
            return _https_delay(core, cancel)
    except Exception:
        return None
    finally:
        if core is not None:
            try:
                core.stop()
            except Exception:
                raise PendingCore(core) from None
    return None


def delay_targets(subscriptions, sid=None, fp=None):
    """Keep aliases together only within a single subscription."""
    targets = {}
    for sub in subscriptions:
        if sid is not None and sub["id"] != sid:
            continue
        for node in sub["nodes"]:
            key = sub["id"], fingerprint(node)
            if fp is None or (sid, fp) == key:
                targets.setdefault(key, node)
    return targets


def start_delay(window, sid=None, fp=None):
    if not window._can_edit_route() or window.proxy_testing:
        return
    targets = deepcopy(delay_targets(window.state["subscriptions"], sid, fp))
    if not targets:
        return
    cancel, finished = threading.Event(), threading.Event()
    results = {}
    progress = {"total": len(targets), "count": 0, "delays": results,
                "targets": frozenset(targets), "current": None}
    window._proxy_job = (progress, cancel, finished)

    def job():
        try:
            for key, node in targets.items():
                if cancel.is_set():
                    break
                progress["current"] = key
                ms = measure_node(node, cancel)
                if cancel.is_set():
                    break
                results[key] = ms
                progress["count"] = len(results)
            return results
        finally:
            progress["current"] = None
            finished.set()

    def done(values):
        # Drop removed and replaced nodes, including stale queued completions.
        current = delay_targets(window.state["subscriptions"])
        cache = {**getattr(window, "_node_delays", {}), **values}
        window._node_delays = {key: ms for key, ms in cache.items() if key in current}
        status = "已停止" if cancel.is_set() else "完成"
        passed = sum(ms is not None for ms in values.values())
        window.log(f"节点延时测试{status}，已测 {len(values)}/{len(targets)} 条，成功 {passed} 条。")

    try:
        window.task(job, done)
    except Exception:
        finished.set()
        window._proxy_job = None
        raise
