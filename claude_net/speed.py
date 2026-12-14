"""One bounded, single-stream LibreSpeed sample via the verified child core only."""
from __future__ import annotations

import http.client
import os
import socket
import ssl
import threading
import time

from .checks import _owner

# Official LibreSpeed server list, Los Angeles (Clouvider).
# https://github.com/librespeed/speedtest/blob/master/server-list.json
HOST = "la.speedtest.clouvider.net"
DOWNLOAD_BYTES = 5 * 1024 * 1024
UPLOAD_BYTES = 1024 * 1024
_EMPTY = "/backend/empty.php"
_DOWNLOAD = "/backend/garbage.php?ckSize=5"
_KEYS = ("latency_ms", "download_mbps", "upload_mbps")


def _checked(port, identity, cancel, deadline):
    if cancel.is_set() or time.monotonic() >= deadline or _owner(port) != identity:
        raise OSError("线路已停止或测速已取消。")


def _read_body(response, expected, cancel, deadline):
    if response.getheader("Content-Encoding", "identity").lower() != "identity":
        raise ValueError()
    size = response.getheader("Content-Length")
    if size is not None and (not size.isdecimal() or int(size) != expected):
        raise ValueError()
    if expected == 0:
        if response.read(1):
            raise ValueError()
        return
    if response.getheader("Content-Type", "").split(";")[0].strip().lower() != "application/octet-stream":
        raise ValueError()
    remaining = expected
    while remaining:
        if cancel.is_set() or time.monotonic() >= deadline:
            raise TimeoutError()
        block = response.read(min(65536, remaining))
        if not block or len(block) > remaining:
            raise ValueError()
        remaining -= len(block)


def _sample(port, identity, cancel, metric, deadline):
    upload = metric == "upload_mbps"
    download = metric == "download_mbps"
    method = "POST" if upload else "GET"
    path = _DOWNLOAD if download else _EMPTY
    payload = os.urandom(UPLOAD_BYTES) if upload else None
    headers = {"Host": HOST, "Accept-Encoding": "identity", "Cache-Control": "no-cache",
               "Connection": "close"}
    if upload:
        headers["Content-Type"] = "application/octet-stream"
        headers["Content-Length"] = str(UPLOAD_BYTES)
    _checked(port, identity, cancel, deadline)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs(ssl.Purpose.SERVER_AUTH)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    conn = http.client.HTTPSConnection("127.0.0.1", port, timeout=8, context=context)
    conn.set_tunnel(HOST, 443)
    conn.auto_open = 0
    finished = threading.Event()
    active_socket = None

    def watchdog():
        # Also interrupt a peer that is sending just enough to avoid a socket timeout.
        while not finished.wait(.08):
            if cancel.is_set() or time.monotonic() >= deadline:
                sock = active_socket or conn.sock
                if sock is not None:
                    try:
                        sock.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                return

    monitor = threading.Thread(target=watchdog, name="speed-cancel", daemon=True)
    monitor.start()
    try:
        conn.connect()  # CONNECT and TLS with the target hostname, never local DNS for HOST.
        active_socket = conn.sock
        _checked(port, identity, cancel, deadline)
        start = time.perf_counter()
        conn.request(method, path, body=payload, headers=headers)
        with conn.getresponse() as response:
            received = time.perf_counter()
            if response.status != 200:
                raise ValueError()
            _read_body(response, DOWNLOAD_BYTES if download else 0, cancel, deadline)
            elapsed = (time.perf_counter() if download else received) - start
        _checked(port, identity, cancel, deadline)
        if elapsed <= 0:
            raise ValueError()
        if metric == "latency_ms":
            return round(elapsed * 1000, 2)
        return round((UPLOAD_BYTES if upload else DOWNLOAD_BYTES) * 8 / elapsed / 1_000_000, 3)
    finally:
        finished.set()
        conn.close()
        monitor.join(timeout=.3)


def measure(port, cancel_event, *, current=None):
    """Return three numeric fields or None per failed check. No retries or direct fallback.

    HTTPS latency excludes tunnel/TLS setup. Throughput includes request/response
    latency, in decimal Mbit/s. Payload budgets are exclusive of protocol overhead.
    """
    result = dict.fromkeys(_KEYS)
    if type(port) is not int or not 1 <= port <= 65535 or cancel_event.is_set():
        return result
    try:
        identity = _owner(port)
    except Exception:
        return result
    end = time.monotonic() + 55
    for metric, timeout in zip(_KEYS, (12, 25, 18)):
        if cancel_event.is_set() or time.monotonic() >= end or (current is not None and not current()):
            break
        try:
            result[metric] = _sample(port, identity, cancel_event, metric, min(end, time.monotonic() + timeout))
        except Exception:
            # Failure is scoped to this sample. Every subsequent one rechecks the same PID + start time.
            result[metric] = None
    return result
