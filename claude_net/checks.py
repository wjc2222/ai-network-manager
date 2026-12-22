"""Read-only environment checks. No direct Internet probes or system DNS lookups."""
from __future__ import annotations

import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import ssl
import subprocess
import sys
from types import SimpleNamespace
from urllib.parse import urlsplit

import psutil

from . import bundled_core, desktop, engine
from .targets import TARGETS, BROWSER_HOSTS


def _row(name, status, detail):
    return {"name": name, "status": status, "detail": detail}


def _claude():
    info = desktop.identify()
    version = info.version if re.fullmatch(r"[0-9.]{1,32}", info.version or "") else ""
    if info.available:
        return "ok", f"{version}  已识别签名与独立资料目录接口。"
    return "warn", (version+"  " if version else "")+"未确认可用的独立启动接口。"


def _core():
    with engine.verified_core() as path:
        proc = subprocess.run([str(path), "-v"], cwd=path.parent, capture_output=True,
                              timeout=5, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    version = re.search(rb"(?i)\bmihomo\s+(?:meta\s+)?v?(\d+\.\d+\.\d+(?:\.\d+)?)\b",
                        proc.stdout[:1024])
    if proc.returncode or not version:
        return "warn", "已找到内核，但版本未核实。"
    number = version[1].decode("ascii")
    if path.name in ("mihomo.exe", "mihomo"):
        if number != bundled_core.MIHOMO_VERSION:
            return "fail", "内置 Mihomo 版本不符，" + bundled_core.REPAIR
        return "ok", f"内置 Mihomo {number}  SHA-256 校验和版本查询正常。"
    return "ok", f"外部 Clash Verge 内核 · Mihomo {number}  版本查询正常。"


def _wininet():
    if sys.platform == "darwin":
        from .mac_proxy import system_proxy
        return system_proxy()
    import winreg
    path = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_READ) as k:
        def get(name, default):
            try:
                return winreg.QueryValueEx(k, name)[0]
            except FileNotFoundError:
                return default
        return get("ProxyEnable", 0), get("ProxyServer", ""), bool(get("AutoConfigURL", ""))


def _local_endpoint(value):
    s = value.strip()
    parsed = urlsplit(s if "://" in s else "//"+s)
    if (not parsed.hostname or not parsed.port or parsed.username is not None
            or parsed.password is not None or parsed.path not in ("", "/")
            or parsed.query or parsed.fragment):
        raise ValueError
    addr = ipaddress.ip_address("127.0.0.1" if parsed.hostname=="localhost" else parsed.hostname)
    if not addr.is_loopback:
        raise ValueError
    return str(addr), parsed.port


def _system():
    enabled, spec, pac = _wininet()
    if enabled != 1:
        return "unknown", ("已设置 PAC，未执行自动配置脚本。" if pac else "手动系统代理未启用，未发起外部请求。")
    try:
        if "=" in spec:
            entries = [x.strip() for x in spec.split(";") if x.strip()]
            pairs = [x.split("=", 1) for x in entries]
            if any(len(x) != 2 for x in pairs):
                raise ValueError
            endpoints = {_local_endpoint(address) for _, address in pairs}
            covers_web = {"http", "https"}.issubset({key.lower().strip() for key, _ in pairs})
        else:
            endpoints, covers_web = {_local_endpoint(spec)}, True
        if not endpoints or len(endpoints)>4:
            raise ValueError
    except (ValueError, TypeError, AttributeError):
        return "warn", "系统代理并非可确认的纯回环地址，未连接该端点。"
    for addr, port in endpoints:
        try:
            # IP literals only. No DNS, HTTP requests or authentication.
            with socket.socket(socket.AF_INET6 if ":" in addr else socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.settimeout(.6)
                sock.connect((addr, port))
        except OSError:
            return "warn", "系统代理已启用，至少一个回环端口不可达。"
    if pac or not covers_web:
        return "warn", "回环端口可达，PAC 或分协议配置的实际选择未核实。"
    return "ok", "手动代理指向本机，回环 TCP 端口可达。"


def _tun():
    stats = psutil.net_if_stats()
    active = [s for name, s in stats.items() if s.isup and
              re.search(r"(?i)wintun|wireguard|mihomo|clash|verge|sing-box|^utun\d+$|(?:^|[^a-z])tun(?:$|[^a-z])",name)]
    if active:
        return "warn", "发现疑似启用的隧道网卡，未核实路由接管。"
    return "unknown", "未发现常见隧道网卡名称，不能据此判断 TUN 开关。"


def _tcp_table(manager_pid):
    if sys.platform != "darwin":
        return psutil.net_connections(kind="tcp")
    # psutil.net_connections() on macOS requires root. Restrict the query to
    # direct children running this app's pinned executable, never all users.
    expected = engine.find_core(for_owner=True)
    table = []
    for proc in psutil.Process(manager_pid).children():
        try:
            if Path(proc.exe()) != expected:
                continue
            for c in proc.net_connections(kind="tcp"):
                table.append(SimpleNamespace(pid=proc.pid, family=c.family,
                                             status=c.status, laddr=c.laddr))
        except psutil.NoSuchProcess:
            continue
    return table


def _owner(port, *, manager_pid=None):
    """Never probe a general system proxy or an arbitrary localhost service."""
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError
    manager_pid = os.getpid() if manager_pid is None else manager_pid
    if type(manager_pid) is not int or manager_pid <= 0:
        raise ValueError
    table = [c for c in _tcp_table(manager_pid)
             if c.status == psutil.CONN_LISTEN and c.laddr]
    listeners = [c for c in table if c.laddr.port == port]
    if (len(listeners) != 1 or listeners[0].family != socket.AF_INET
            or listeners[0].laddr.ip != "127.0.0.1" or not listeners[0].pid):
        raise ValueError
    process = psutil.Process(listeners[0].pid)
    own = [c for c in table if c.pid == process.pid]
    if (len(own)>2 or any(c.family != socket.AF_INET or c.laddr.ip!="127.0.0.1" for c in own)
            or process.ppid() != manager_pid
            or Path(process.exe()).absolute() != engine.find_core(for_owner=True).absolute()
            or not engine._owns_listener(process.pid, port)):
        raise ValueError
    return process.pid, process.create_time()


def _valid_answer(obj):
    name = "one.one.one.one"
    def valid(record):
        return (isinstance(record,dict) and type(record.get("type")) is int and record["type"]==1
                and isinstance(record.get("name"),str) and record["name"].lower() in (name, name+"."))
    if (not isinstance(obj,dict) or type(obj.get("Status")) is not int or obj["Status"]!=0
            or obj.get("TC") is not False or not isinstance(obj.get("Question"),list)
            or len(obj["Question"])!=1 or not valid(obj["Question"][0])
            or not isinstance(obj.get("Answer"),list) or not obj["Answer"]):
        return False
    return all(valid(rec) and rec.get("data") in ("1.1.1.1","1.0.0.1") for rec in obj["Answer"])


def _doh(port, identity):
    # CONNECT to an IP literal, never to a hostname resolved by this machine.
    # TLS still validates the public resolver certificate against its IP SAN.
    conn = http.client.HTTPSConnection("127.0.0.1", port, timeout=7, context=ssl.create_default_context())
    try:
        conn.set_tunnel("1.1.1.1", 443)
        if _owner(port) != identity:
            return "unknown", "检测期间代理进程已变化。"
        conn.request("GET", "/dns-query?name=one.one.one.one&type=A", headers={
            "Host":"1.1.1.1", "Accept":"application/dns-json", "Connection":"close"})
        resp = conn.getresponse()
        mime = resp.getheader("Content-Type", "").split(";")[0].lower().strip()
        if resp.status != 200 or mime not in ("application/dns-json","application/json"):
            return "fail", "专用代理上的 DoH 响应无效，未跟随重定向。"
        body = resp.read(16385)
        if len(body)>16384 or not _valid_answer(json.loads(body)):
            return "fail", "DoH 返回的域名、记录类型或地址不符合预期。"
        if _owner(port) != identity:
            return "unknown", "检测期间代理进程已变化。"
        return "ok", "经专用代理向 Cloudflare 查询 A 记录成功，未验证全机 DNS。"
    finally:
        conn.close()


def _antigravity():
    from . import antigravity
    info=antigravity.identify()
    return ("ok",info.version+"  已匹配官方发行包。") if info.available else ("warn",info.reason)


def _browser(name, locate, check_policy):
    try:
        locate()
        check_policy()
    except desktop.DesktopError as e:return "warn",str(e)
    return "ok",f"已找到 {name}，网页使用独立资料目录。"


def _edge():
    return _browser("Edge",desktop.edge_executable,desktop.check_edge_proxy_policy)


def _chrome():
    return _browser("Chrome",desktop.chrome_executable,desktop.check_chrome_proxy_policy)


def run_checks(port=None,target="desktop",*,current=None):
    """Return presentation-safe rows. A missing or stale port never falls back."""
    rows = []
    if target in BROWSER_HOSTS:
        app=(TARGETS[target].title,_chrome if BROWSER_HOSTS[target]=="Chrome" else _edge)
    else:
        app=("Antigravity",_antigravity) if target=="antigravity" else ("Claude Desktop",_claude)
    for label, check in [app, ("Mihomo 内核",_core),
                         ("系统代理",_system), ("TUN 网卡",_tun)]:
        try:
            status, detail = check()
        except engine.EngineError as error:
            status, detail = "fail", str(error)
        except Exception:
            status, detail = "unknown", "无法读取此项状态。"
        rows.append(_row(label,status,detail))
    listener = ("unknown","未启动专用代理。")
    doh = ("unknown","请先验证线路，再检测专用代理上的 DoH。")
    if port is not None and port != 0:
        try:
            owner = _owner(port)
            if current is not None and not current():
                raise ValueError
        except (ValueError,engine.EngineError):
            listener = ("fail","未匹配本管理器内核的独占回环监听，已跳过联网探测。")
            doh = ("unknown","无法确认专用端口归属，未发起请求。")
        except Exception:
            listener = ("unknown","未能核实监听范围与进程归属。")
            doh = ("unknown","无法确认专用端口归属，未发起请求。")
        else:
            listener = ("ok",f"内核监听均限本机，HTTP 端口为 {port}。")
            try:
                doh = _doh(port, owner)
            except (ValueError,engine.EngineError,psutil.Error):
                doh = ("unknown","端口归属变化或响应无法核实。")
            except Exception:
                doh = ("fail","专用代理上的 HTTPS 查询失败，未改用系统解析。")
    rows.append(_row("专用端口",*listener))
    rows.append(_row("DoH 解析",*doh))
    rows.append(_row("公网 IPv6","unknown","专用内核配置拒绝 IPv6，实际阻断和应用绕行尚未验证。"))
    return rows
