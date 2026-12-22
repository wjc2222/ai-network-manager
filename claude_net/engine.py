"""Isolated HTTP proxy and authenticated local-only controller. No TUN or OS changes."""
from __future__ import annotations

import atexit
from contextlib import contextmanager, ExitStack
import ctypes
from ctypes import wintypes as wt
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import socket
import ssl
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
import uuid

from . import bundled_core


FRONT = "Front"
EXIT = "Residential"
SUBSCRIPTION = "Subscription"
# Show unexpected routes in diagnostics too, but never generate a DIRECT route.
_VISIBLE_PROXIES = (EXIT, FRONT, SUBSCRIPTION, "REJECT", "DIRECT", "GLOBAL")
_PROBES = (("api.ipify.org", "/"), ("checkip.amazonaws.com", "/"))
_DISCOVERY = object()
DELAY_HOST = "www.gstatic.com"
_DOH = "https://1.1.1.1/dns-query"


class EngineError(RuntimeError):
    """Safe for presentation. Never includes credentials, node labels or raw core logs."""


class ExitMismatch(EngineError):
    """Two independent sources agreed, but not on the pinned exit. Keep IP out of logs."""
    def __init__(self, observed):
        super().__init__("双点实测与锁定的出口 IP 不符，已拒绝使用该线路。")
        self.observed = observed


class EngineStopError(EngineError):
    """Keep this instance and retry stop() before starting a new core."""


def _verge_core() -> Path:
    """Source checkout compatibility only."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SOFTWARE\Microsoft\Windows\CurrentVersion", 0,
                            winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
            root = Path(winreg.QueryValueEx(key, "ProgramFilesDir")[0])
        for sub in ("Clash Verge", "Clash Verge Rev"):
            exe = root / sub / "verge-mihomo.exe"
            if exe.is_file() and exe.resolve() == exe.absolute() and root.is_absolute():
                return exe
    except (OSError, ValueError):
        pass
    raise EngineError("未找到 core/mihomo.exe 或系统 Program Files 下的 Clash Verge 稳定版内核。")


def _select_core():
    frozen = getattr(sys, "frozen", False)
    if sys.platform == "darwin":
        base = (Path(sys.executable).resolve().parents[1] / "Resources"
                if frozen else Path(__file__).resolve().parents[1])
        return base / "core" / "mihomo", True
    if os.name != "nt":
        raise EngineError("当前版本仅支持 Windows 和 Apple 芯片 Mac。")
    base = Path(sys.executable).parent if frozen else Path(__file__).parents[1]
    path = base / "core" / "mihomo.exe"
    try:
        for part in (path.parent, path):
            if part.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise EngineError("内置 Mihomo 内核路径发生重定向，已拒绝使用。")
    except FileNotFoundError:
        if not frozen:
            return _verge_core(), False
        raise EngineError("缺少内置内核 core/mihomo.exe，" + bundled_core.REPAIR) from None
    except OSError:
        raise EngineError("无法读取内置 Mihomo 内核，请检查文件和权限。") from None
    return path, True


@contextmanager
def verified_core(expected=None, *, for_owner=False):
    """Hold the validated executable through process creation."""
    path, bundled = _select_core()
    if expected is not None and path != expected:
        raise EngineError("代理内核路径已变化，请重新验证线路。")
    try:
        with ExitStack() as stack:
            bundled_core.pin(stack, path, bundled=bundled, for_owner=for_owner)
            yield path
    except bundled_core.CoreError as error:
        raise EngineError(str(error)) from None


def find_core(*, for_owner=False) -> Path:
    with verified_core(for_owner=for_owner) as path:
        return path


def core_label() -> str:
    if find_core().name in ("mihomo.exe", "mihomo"):
        return f"内置 Mihomo {bundled_core.MIHOMO_VERSION}"
    return "外部 Clash Verge 内核"


def _str(value, *, empty=False, limit=4096):
    if (not isinstance(value, str) or (not empty and not value) or len(value)>limit
            or any(ord(c)<32 or ord(c)==127 for c in value)):
        raise EngineError("节点配置含有无效字符串。")
    return value


def _host(value, *, endpoint=False):
    value = _str(value, limit=253).strip()
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        try:
            value = value.rstrip(".").encode("idna").decode("ascii").lower()
        except UnicodeError:
            raise EngineError("代理服务器域名无效。") from None
        labels = value.split(".")
        if (len(labels)<2 or len(value)>253 or
                any(not re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", label)
                    for label in labels) or not re.search("[a-zA-Z]", labels[-1])):
            raise EngineError("代理服务器需使用有效域名或 IP 地址。")
        if endpoint and (value=="localhost" or value.endswith((".localhost",".local"))):
            raise EngineError("代理链不能使用本机或局域网端点。")
        return value
    if "%" in value or (endpoint and (not ip.is_global or ip.is_multicast)):
        raise EngineError("代理端点需使用公网地址，不允许回环或局域网地址。")
    return str(ip)


def _port(value):
    if type(value) is not int or not 1 <= value <= 65535:
        raise EngineError("代理端口必须为 1 到 65535 的整数。")
    return value


_SHARED = {"name", "server", "port", "type", "udp", "tls", "sni", "servername",
           "skip-cert-verify", "alpn", "client-fingerprint", "fingerprint",
           "tfo", "mptcp", "ip-version"}
_FIELDS = {
    "http": {"username","password","headers"}, "socks5": {"username","password"},
    "ss": {"password","cipher","udp-over-tcp","udp-over-tcp-version"},
    "trojan": {"password","network","ws-opts","grpc-opts","reality-opts"},
    "hysteria2": {"password","ports","hop-interval","up","down","obfs","obfs-password"},
    "vless": {"uuid","flow","network","ws-opts","grpc-opts","reality-opts",
              "packet-encoding","xudp","encryption"},
    "vmess": {"uuid","alterId","cipher","network","ws-opts","grpc-opts",
              "packet-encoding","xudp","authenticated-length","global-padding"},
}
_BOOL = {"tls","tfo","mptcp","authenticated-length","global-padding"}


def _headers(value):
    if not isinstance(value, dict) or len(value)>12:
        raise EngineError("节点请求头格式不受支持。")
    result = {}
    for k,v in value.items():
        if _str(k).lower() not in {"host","user-agent","origin","referer","sec-websocket-protocol"}:
            raise EngineError("节点含有未支持的自定义请求头。")
        result[k] = _str(v)
    return result


def _opts(value, allowed):
    if not isinstance(value,dict) or set(value)-allowed:
        raise EngineError("节点传输选项不受支持。")
    return value


def _hy2(raw,out):
    """Transport-only QUIC to one front host. No realm, STUN, or auxiliary peers."""
    if (set(raw) & {"tfo","mptcp","ip-version","client-fingerprint","servername"}
            or raw.get("tls",True) is not True or raw.get("alpn",["h3"])!=["h3"]):
        raise EngineError("Hysteria 2 仅支持启用证书校验的 h3 节点。")
    out["skip-cert-verify"]=False
    if "ports" in raw:
        span=_str(raw["ports"],limit=11)
        m=re.fullmatch(r"([1-9][0-9]{0,4})-([1-9][0-9]{0,4})",span)
        if not m:
            raise EngineError("Hysteria 2 仅支持同一主机的一段端口范围。")
        lo,hi=map(int,m.groups())
        if not (lo<hi<=65535 and hi-lo<=10000):
            raise EngineError("Hysteria 2 跳跃端口范围无效或过大。")
        out["ports"]=span
    if "hop-interval" in raw:
        n=raw["hop-interval"]
        if "ports" not in out or type(n) is not int or not 10<=n<=3600:
            raise EngineError("Hysteria 2 端口跳跃间隔无效。")
        out["hop-interval"]=n
    for k in ("up","down"):
        if k in raw:
            n=raw[k]
            if type(n) is not int or not 1<=n<=100000:
                raise EngineError("Hysteria 2 带宽应为有效的整数 Mbps。")
            out[k]=n
    if "obfs" in raw or "obfs-password" in raw:
        if raw.get("obfs")!="salamander":
            raise EngineError("Hysteria 2 混淆选项不受支持。")
        out["obfs"]="salamander"
        out["obfs-password"]=_str(raw.get("obfs-password"))


def _node(raw, residential):
    if not isinstance(raw,dict):
        raise EngineError("请先选择一个实际代理节点。")
    kind = _str(raw.get("type")).lower()
    as_https = kind == "https"
    if as_https:
        kind = "http"
    if kind not in _FIELDS or residential and kind not in {"http","socks5"}:
        raise EngineError("该代理协议暂不受支持。")
    if set(raw) - (_SHARED | _FIELDS[kind]):
        raise EngineError("节点包含不受支持的字段、外部依赖或已有前置链。")
    if raw.get("skip-cert-verify", False) is not False:
        raise EngineError("不允许跳过 TLS 证书校验。")
    out = {"name": EXIT if residential else FRONT, "type":kind,
           "server":_host(raw.get("server"),endpoint=True), "port":_port(raw.get("port")),
           "udp": False}
    for k in _BOOL & raw.keys():
        if type(raw[k]) is not bool:
            raise EngineError("节点布尔选项格式无效。")
        out[k]=raw[k]
    if as_https:
        out["tls"]=True
    for k in ("sni","servername"):
        if k in raw:
            out[k]=_host(raw[k])
    if "client-fingerprint" in raw:
        out["client-fingerprint"]=_str(raw["client-fingerprint"],limit=48)
    if "fingerprint" in raw:
        f = _str(raw["fingerprint"]).replace(":","")
        if not re.fullmatch(r"[0-9a-fA-F]{64}",f):
            raise EngineError("节点的证书指纹格式无效。")
        out["fingerprint"]=f
    if "alpn" in raw:
        a=raw["alpn"]
        if not isinstance(a,list) or len(a)>12:
            raise EngineError("节点的 ALPN 格式无效。")
        out["alpn"]=[_str(v, limit=50) for v in a]
    if kind=="hysteria2":
        _hy2(raw,out)
    for k in ("username","password","cipher","flow","encryption"):
        if k in raw: out[k]=_str(raw[k],empty=True)
    if "uuid" in raw:
        try: out["uuid"]=str(uuid.UUID(_str(raw["uuid"])))
        except ValueError: raise EngineError("节点 UUID 格式无效。") from None
    if "alterId" in raw:
        n=raw["alterId"]
        if type(n) is not int or not 0<=n<=65535: raise EngineError("节点 alterId 无效。")
        out["alterId"]=n
    if "network" in raw:
        if raw["network"] not in ("tcp","ws","grpc"):
            raise EngineError("当前仅支持 TCP、WebSocket 和 gRPC 传输。")
        out["network"]=raw["network"]
    if "headers" in raw: out["headers"]=_headers(raw["headers"])
    if "ws-opts" in raw:
        opts=_opts(raw["ws-opts"],{"path","headers","max-early-data","early-data-header-name"})
        ws={}
        if "path" in opts: ws["path"]=_str(opts["path"])
        if "headers" in opts: ws["headers"]=_headers(opts["headers"])
        if "max-early-data" in opts:
            n=opts["max-early-data"]
            if type(n) is not int or not 0<=n<=1048576: raise EngineError("WebSocket 选项无效。")
            ws["max-early-data"]=n
        if "early-data-header-name" in opts:
            name=_str(opts["early-data-header-name"])
            if not re.fullmatch("[a-zA-Z0-9-]{1,80}",name): raise EngineError("WebSocket 请求头名无效。")
            ws["early-data-header-name"]=name
        out["ws-opts"]=ws
    if "grpc-opts" in raw:
        opts=_opts(raw["grpc-opts"],{"grpc-service-name"})
        out["grpc-opts"]={k:_str(v,empty=True) for k,v in opts.items()}
    if "reality-opts" in raw:
        opts=_opts(raw["reality-opts"],{"public-key","short-id"})
        out["reality-opts"]={k:_str(v,empty=k=="short-id",limit=150) for k,v in opts.items()}
    if (kind in ("trojan","ss","hysteria2") and not out.get("password") or
            kind in ("vless","vmess") and not out.get("uuid") or
            kind=="ss" and not out.get("cipher")):
        raise EngineError("节点缺少必要的认证字段。")
    return out


def normalize_blocked(items):
    """Exact hosts and suffixes only. Never accept fragments of the Mihomo rule syntax."""
    if not isinstance(items,(list,tuple)) or len(items)>512:
        raise EngineError("请按行填写禁止访问的域名，最多 512 条。")
    result=[]
    for item in items:
        token=_str(item,limit=260).strip()
        suffix=token.startswith((".","*."))
        name=token[2:] if token.startswith("*.") else token[1:] if suffix else token
        if not name or name.endswith("..") or any(c.isspace() for c in name):
            raise EngineError("禁止规则仅支持域名或以 *. 开头的域名后缀。")
        try:
            host=_host(name,endpoint=True)
        except EngineError:
            raise EngineError("请只填写有效域名或 *.域名，不要填写 URL、端口或路由语句。") from None
        try:ipaddress.ip_address(host)
        except ValueError:pass
        else:raise EngineError("禁止规则只接受域名，不接受 IP 地址。")
        if any(probe==host or (suffix and probe.endswith("."+host)) for probe,_ in _PROBES):
            raise EngineError("该规则会阻止出口核验，请移除。")
        normalized=("*." if suffix else "")+host
        if normalized not in result:result.append(normalized)
    return result


def _config(front, residential, port, blocked=(), *, route="chain"):
    # Construct only the requested topology. Never infer a shorter route from
    # a missing node, or copy a dialer / group from the imported subscription.
    if route == "chain":
        a,b=_node(front,False),_node(residential,True)
        lo,hi=map(int,a["ports"].split("-")) if "ports" in a else (a["port"],a["port"])
        if a["server"]==b["server"] and (a["port"]==b["port"] or lo<=b["port"]<=hi):
            raise EngineError("前置与家宽端点相同，已拒绝循环链路。")
        b["dialer-proxy"]=FRONT
        proxies=[a,b]
    elif route == "subscription" and residential is None:
        proxies=[{**_node(front,False),"name":SUBSCRIPTION}]
    elif route == "residential" and front is None:
        proxies=[_node(residential,True)]
    else:
        raise EngineError("线路模式与代理节点不匹配，已取消启动。")
    outbound=proxies[-1]["name"]
    denied=[("DOMAIN-SUFFIX,"+name[2:] if name.startswith("*.") else "DOMAIN,"+name)+",REJECT"
            for name in normalize_blocked(blocked)]
    return {"port":port, "allow-lan":False, "bind-address":"127.0.0.1", "mode":"rule",
            "ipv6":False, "log-level":"silent", "find-process-mode":"off",
            "external-controller":"", "geodata-mode":False, "geo-auto-update":False,
            "tun":{"enable":False}, "sniffer":{"enable":False},
            "profile":{"store-selected":False,"store-fake-ip":False},
            "dns":{"enable":True,"listen":"","ipv6":False,"enhanced-mode":"redir-host",
                   "use-hosts":False,"use-system-hosts":False,"prefer-h3":False,
                   "respect-rules":True,
                   "default-nameserver":[_DOH], "proxy-server-nameserver":[_DOH],
                   "nameserver":[_DOH+"#"+outbound],"fallback":[],
                   "fallback-filter":{"geoip":False}},
            "proxies":proxies,
            "rules":["NETWORK,UDP,REJECT","IP-CIDR6,::/0,REJECT,no-resolve",*denied,"MATCH,"+outbound]}


def _free_port():
    with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as s:
        if os.name == "nt":
            s.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        s.bind(("127.0.0.1",0))
        return s.getsockname()[1]


def _owns_listener(pid, port, controller=None, *, check_release=False):
    if sys.platform == "darwin":
        # System-wide socket enumeration requires root on macOS. Inspect only
        # our child and require both listeners on IPv4 loopback, no extras.
        import psutil
        try:
            proc = psutil.Process(pid)
            ours = [(c.family, c.laddr.ip, c.laddr.port)
                    for c in proc.net_connections(kind="tcp")
                    if c.status == psutil.CONN_LISTEN and c.laddr]
            if check_release:
                return any(lp == port for _, _, lp in ours)
            loop = (socket.AF_INET, "127.0.0.1")
            if (not proc.is_running() or not 1 <= len(ours) <= 2
                    or any(addr[:2] != loop for addr in ours)):
                return False
            ports = [lp for _, _, lp in ours]
            if controller is not None:
                return port != controller and set(ports) == {port, controller}
            return ports.count(port) == 1
        except psutil.NoSuchProcess:
            return False
        except (OSError, psutil.Error):
            if check_release:
                raise EngineStopError("无法核实专用内核的监听端口是否已释放。") from None
            return False
    # TCP_TABLE_OWNER_PID_LISTENER, MIB_TCPROW_OWNER_PID (six 4-byte fields).
    f=ctypes.WinDLL("iphlpapi", use_last_error=True).GetExtendedTcpTable
    f.argtypes=[ctypes.c_void_p,ctypes.POINTER(wt.DWORD),wt.BOOL,wt.ULONG,ctypes.c_int,wt.ULONG]
    f.restype=wt.DWORD
    size=wt.DWORD(0)
    for _ in range(4):
        buf=ctypes.create_string_buffer(size.value) if size.value else None
        status=f(buf,ctypes.byref(size),False,socket.AF_INET,3,0)
        if status==122: continue
        if status or buf is None:
            if check_release:raise EngineStopError("无法核实专用内核的监听端口是否已释放。")
            return False
        data=buf.raw
        count=struct.unpack_from("<I",data)[0]
        ours=[(addr,socket.ntohs(lp & 65535))
              for _,addr,lp,_,_,owner in struct.iter_unpack("<6I",data[4:4+24*count])
              if owner==pid]
        loop=int.from_bytes(socket.inet_aton("127.0.0.1"),"little")
        if check_release:
            return any(lp==port for _,lp in ours)
        if controller is not None:
            return port!=controller and len(ours)==2 and set(ours)=={(loop,port),(loop,controller)}
        return (loop,port) in ours and all(addr==loop for addr,_ in ours)
    if check_release:raise EngineStopError("无法核实专用内核的监听端口是否已释放。")
    return False


class _Basic(ctypes.Structure):
    _fields_=[("PerProcessUserTimeLimit",ctypes.c_int64),("PerJobUserTimeLimit",ctypes.c_int64),
              ("LimitFlags",wt.DWORD),("MinimumWorkingSetSize",ctypes.c_size_t),
              ("MaximumWorkingSetSize",ctypes.c_size_t),("ActiveProcessLimit",wt.DWORD),
              ("Affinity",ctypes.c_size_t),("PriorityClass",wt.DWORD),("SchedulingClass",wt.DWORD)]


class _Extended(ctypes.Structure):
    _fields_=[("BasicLimitInformation",_Basic),("IoInfo",ctypes.c_uint64*6),
              ("ProcessMemoryLimit",ctypes.c_size_t),("JobMemoryLimit",ctypes.c_size_t),
              ("PeakProcessMemoryUsed",ctypes.c_size_t),("PeakJobMemoryUsed",ctypes.c_size_t)]


class _Job:
    def __init__(self):
        self.k=ctypes.WinDLL("kernel32",use_last_error=True)
        def api(name,restype,*args):
            f=getattr(self.k,name); f.argtypes=args; f.restype=restype; return f
        create=api("CreateJobObjectW",wt.HANDLE,ctypes.c_void_p,wt.LPCWSTR)
        configure=api("SetInformationJobObject",wt.BOOL,wt.HANDLE,ctypes.c_int,
                      ctypes.c_void_p,wt.DWORD)
        self.assign=api("AssignProcessToJobObject",wt.BOOL,wt.HANDLE,wt.HANDLE)
        self.close_handle=api("CloseHandle",wt.BOOL,wt.HANDLE)
        self.h=create(None,None)
        info=_Extended(); info.BasicLimitInformation.LimitFlags=0x2000  # KILL_ON_JOB_CLOSE
        if not self.h or not configure(self.h,9,ctypes.byref(info),ctypes.sizeof(info)):
            self.close()
            raise EngineError("无法建立 Windows 作业对象，已取消启动。")

    def attach(self,p):
        if not self.assign(self.h,int(p._handle)):
            raise EngineError("无法绑定自有内核的退出保护，已取消启动。")

    def close(self):
        if self.h:
            self.close_handle(self.h); self.h=None


class _MacJob:
    """The manager is Mihomo's parent. A separate pipe watches for a manager crash."""
    _watcher = None

    def attach(self, proc):
        # Join the core's dedicated group so its ID cannot be reused while the
        # watcher is alive. EOF means the manager exited without stopping us.
        self._watcher = subprocess.Popen(
            ["/bin/sh", "-c", "read -r finished || kill -KILL 0"],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            env={}, process_group=proc.pid)

    def watching(self):
        return self._watcher is not None and self._watcher.poll() is None

    def close(self):
        if self._watcher is not None:
            self._watcher.communicate(b"done\n", timeout=3)
            self._watcher = None


def _probe(port, host, path, *, durations=None):
    # CONNECT explicitly to this socket. Never consult system proxy, no_proxy or DNS for host.
    conn=http.client.HTTPSConnection("127.0.0.1",port,timeout=8,context=ssl.create_default_context())
    try:
        conn.set_tunnel(host,443)
        started = time.perf_counter()
        conn.request("GET",path,headers={"Host":host,"Accept":"text/plain","Connection":"close"})
        response=conn.getresponse()
        if response.status!=200:
            raise EngineError("出口探测服务未返回成功状态。")
        body=response.read(129)
        if durations is not None:
            durations.append(time.perf_counter() - started)
        if len(body)>128:
            raise EngineError("出口探测服务响应无效。")
        return str(ipaddress.ip_address(body.decode("ascii").strip()))
    except (ValueError,UnicodeError,OSError,http.client.HTTPException):
        raise EngineError("无法经当前线路完成 HTTPS 出口探测，请检查代理认证和连通性。") from None
    finally:
        conn.close()


def _connection_id(value):
    if not isinstance(value,str) or not re.fullmatch(
            r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}",value):
        raise EngineError("连接编号无效。")
    return value


def _nonnegative(value):
    return value if type(value) is int and 0<=value<2**64 else 0


def _visible_connection(row,private_hosts):
    if not isinstance(row,dict):return None
    try: cid=_connection_id(row.get("id"))
    except EngineError:return None
    meta=row.get("metadata")
    if not isinstance(meta,dict):return None
    # Suppress internal resolver and transport records, never return raw metadata.
    if str(meta.get("type","")).lower() in {"inner","dns","internal"}:return None
    try:host=_host(meta.get("host") or meta.get("destinationIP"))
    except EngineError:host=""
    if host in private_hosts:host=""
    raw=row.get("chains")
    chains=[v for v in raw[:16] if v in _VISIBLE_PROXIES] if isinstance(raw,list) else []
    net=meta.get("network")
    rule=row.get("rule")
    start=row.get("start")
    return {"id":cid,"host":host,"network":net if net in ("tcp","udp") else "",
            "chains":chains,"rule":rule if isinstance(rule,str) and re.fullmatch(r"[A-Za-z0-9_-]{1,40}",rule) else "",
            "upload":_nonnegative(row.get("upload")),"download":_nonnegative(row.get("download")),
            "start":start if isinstance(start,str) and re.fullmatch(
                r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:.]{8,22}(?:Z|[+-][0-9]{2}:[0-9]{2})",start) else ""}


def _visible_rules(rows):
    result=[]
    for row in rows:
        if not isinstance(row,dict):continue
        kind,payload,proxy=row.get("type"),row.get("payload",""),row.get("proxy")
        if not isinstance(kind,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,40}",kind):continue
        if proxy not in _VISIBLE_PROXIES:continue
        if not isinstance(payload,str) or not re.fullmatch(r"[A-Za-z0-9.*:/_-]{0,256}",payload):payload=""
        result.append({"type":kind,"payload":payload,"proxy":proxy})
    return result


def _public_ipv4(value):
    if not isinstance(value,str):
        raise ValueError
    ip=ipaddress.IPv4Address(value)
    if not ip.is_global or ip.is_multicast:
        raise ValueError
    return str(ip)


class Engine:
    """Owns exactly one supervised, stdin-configured core and its transient empty home."""
    @classmethod
    def _for_delay(cls,core_path,node):
        """The short-lived loopback listener must never provide general proxy access."""
        core = cls(core_path,node,None,"",route="subscription")
        core._cfg["rules"][-1:]=[f"AND,((DOMAIN,{DELAY_HOST}),(DST-PORT,443)),{SUBSCRIPTION}", "MATCH,REJECT"]
        return core

    @classmethod
    def _for_discovery(cls,core_path,front,residential,blocked=(),*,route):
        """One-shot residential check. Never hand this listener to an application."""
        if route not in ("chain","residential"):
            raise EngineError("检测出口需要家宽线路。")
        return cls(core_path,front,residential,_DISCOVERY,blocked,route=route)

    def __init__(self,core_path,front,residential,expected_ip,blocked=(),*,route="chain"):
        try:
            self._core=find_core()
            if Path(core_path).absolute()!=self._core:
                raise EngineError("拒绝使用安装目录外的代理内核。")
            discover=expected_ip is _DISCOVERY and route in ("chain","residential")
            self._expected=None if discover or (route=="subscription" and expected_ip=="") else _public_ipv4(expected_ip)
        except (ValueError,TypeError,OSError):
            raise EngineError("内核路径或预期公网 IPv4 地址无效。") from None
        self._cfg=_config(front,residential,0,blocked,route=route)
        if discover:
            # Even another local client cannot reuse the unpinned port for general traffic.
            self._cfg["rules"][-1:]=[f"AND,((DOMAIN,{host}),(DST-PORT,443)),{EXIT}" for host,_ in _PROBES]+["MATCH,REJECT"]
        self.port=0; self._proc=None; self._job=None; self._home=None
        self._control=0; self._secret=None
        self._stopping=False
        self._private_hosts={value for node in self._cfg["proxies"]
                             for key,value in node.items() if key in ("server","sni","servername")}
        self._lock=threading.RLock()

    def alive(self):
        with self._lock:
            return bool(not self._stopping and self._proc is not None and self._proc.poll() is None and self.port and
                        (not isinstance(self._job, _MacJob) or self._job.watching()) and
                        _owns_listener(self._proc.pid,self.port,self._control))

    def start(self):
        with self._lock:
            if self._stopping:
                raise EngineStopError("上一次关闭尚未确认，请在原实例上重试停止。")
            if self.alive(): return self.port
            self.stop()
            try:
                port=_free_port()
                self._control=_free_port()
                while self._control==port:self._control=_free_port()
                self._secret=secrets.token_urlsafe(32)
                self._home=tempfile.TemporaryDirectory(prefix="ClaudeNet-core-")
                macos = sys.platform == "darwin"
                self._job = _MacJob() if macos else _Job()
                # No inherited proxy/Go/Mihomo/debug options. Do not expose profiles in argv or logs.
                env={k:v for k,v in os.environ.items() if k.upper() in
                     {"SYSTEMROOT","WINDIR","TEMP","TMP","SYSTEMDRIVE","TZ"}}
                if macos:
                    env = {"HOME": self._home.name, "TMPDIR": self._home.name}
                with verified_core(self._core) as path:
                    self._proc=subprocess.Popen([str(path),"-d",self._home.name,"-f","-"],
                        stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                        cwd=str(path.parent),env=env,process_group=0 if macos else -1,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                self._job.attach(self._proc)
                with self._proc.stdin as stream:
                    stream.write(json.dumps({**self._cfg,"port":port,
                        "external-controller":f"127.0.0.1:{self._control}",
                        "external-controller-cors":{"allow-origins":[],"allow-private-network":False},
                        "secret":self._secret}).encode("utf-8"))
                for _ in range(100):
                    if self._proc.poll() is not None: break
                    if _owns_listener(self._proc.pid,port,self._control):
                        self.port=port
                        self._request("/version",anonymous=True)
                        self._request("/version")
                        atexit.register(self.stop)
                        return port
                    time.sleep(.05)
                raise EngineError("隔离内核未能在专用回环端口开始监听，已停止。")
            except BaseException as e:
                self.stop()
                if isinstance(e,(EngineError,KeyboardInterrupt,SystemExit)): raise
                raise EngineError("启动隔离内核失败，未更改系统网络。") from None

    def _request(self,path,*,anonymous=False,delete=False):
        # The native pipe endpoint in Mihomo 1.19.33 accepts unauthenticated
        # requests. Use only this core's authenticated 127.0.0.1 listener.
        if not self.alive() or not self._secret:
            raise EngineError("专用内核未运行，无法读取实时数据。")
        conn=http.client.HTTPConnection("127.0.0.1",self._control,timeout=3)
        try:
            conn.connect()
            if not self.alive():raise EngineError("控制端口归属已改变，已取消请求。")
            headers={"Connection":"close","Accept":"application/json"}
            if not anonymous:headers["Authorization"]="Bearer "+self._secret
            conn.request("DELETE" if delete else "GET",path,headers=headers)
            response=conn.getresponse()
            if anonymous:
                if response.status not in (401,403):
                    raise EngineError("本地控制接口未拒绝匿名访问，已取消启动。")
                return None
            if delete and response.status in (200,204):return True
            if response.status!=200:raise EngineError("本地控制接口未能完成请求。")
            data=response.read(8*1024*1024+1)
            if len(data)>8*1024*1024:raise EngineError("本次连接表过大，未读取不完整的数据。")
            obj=json.loads(data)
            if not isinstance(obj,dict):raise EngineError("内核响应格式异常。")
            return obj
        except (OSError,http.client.HTTPException,ValueError,RecursionError):
            raise EngineError("未能读取专用内核的实时数据。") from None
        finally:conn.close()

    def _connections(self):
        doc=self._request("/connections")
        raw=doc.get("connections") or []
        if not isinstance(raw,list):raise EngineError("实时连接表格式异常。")
        rows=[v for row in raw if (v:=_visible_connection(row,self._private_hosts)) is not None]
        return {"connections":rows,"uploadTotal":_nonnegative(doc.get("uploadTotal")),
                "downloadTotal":_nonnegative(doc.get("downloadTotal"))}

    def snapshot(self):
        with self._lock:
            status=self._connections()
            rows=self._request("/rules").get("rules")
            if not isinstance(rows,list):raise EngineError("内核生效规则格式异常。")
            status["rules"]=_visible_rules(rows)
            return status

    def close_connection(self,connection_id):
        with self._lock:
            cid=_connection_id(connection_id)
            if not any(c["id"]==cid for c in self._connections()["connections"]):
                raise EngineError("连接已结束或不属于当前专用内核。")
            return self._request("/connections/"+cid,delete=True)

    def verify(self):
        with self._lock:
            if not self.alive():
                raise EngineError("专用代理未就绪，已取消出口核验。")
            answers, durations = [], []
            for host,path in _PROBES:
                if not self.alive():
                    raise EngineError("核验过程中隔离内核已退出。")
                answers.append(_probe(self.port,host,path,durations=durations))
            if not self.alive(): raise EngineError("核验过程中隔离内核已退出。")
            if len(set(answers)) != 1 or len({host for host,_ in _PROBES}) < 2:
                raise EngineError("两个探测点的结果不一致，未确认出口。")
            try:
                observed = _public_ipv4(answers[0])
            except ValueError:
                raise EngineError("未测得有效的公网 IPv4 出口。") from None
            if self._expected is None:
                # Subscription first use or one-shot discovery. Never clear this on stop/start,
                # or a reconnect of this Engine could silently change identity.
                self._expected=observed
            elif observed != self._expected:
                raise ExitMismatch(observed)
            # Only a complete, trusted pair contributes an HTTPS response time.
            latency = round(1000 * sum(durations) / len(answers)) if len(durations) == len(answers) else None
            return {"ok":True,"ip":observed,"probes":[x[0] for x in _PROBES],"latency_ms":latency}

    def stop(self):
        """Idempotent on success. Preserve process, ports and cache until verified."""
        with self._lock:
            self._stopping=True
            self._secret=None
            try:
                self._finish_stop()
            except EngineStopError:
                raise
            except Exception:
                raise EngineStopError("专用内核关闭未完成，请重试停止。") from None
            self._stopping=False
            atexit.unregister(self.stop)

    def _finish_stop(self):
        proc=self._proc
        if self._job and not isinstance(self._job, _MacJob):
            self._job.close(); self._job=None
        if proc:
            if proc.stdin and not proc.stdin.closed:
                try:proc.stdin.close()
                except OSError:pass
            if proc.poll() is None:
                try:proc.kill()
                except OSError:pass
            proc.wait(timeout=8)
            if proc.poll() is None:
                raise EngineStopError("尚未确认专用内核进程已退出。")
            # Windows may briefly retain listeners after process exit. Both the
            # proxy and authenticated controller must disappear for this PID.
            ports=[p for p in (self.port,self._control) if p]
            for _ in range(120):
                if not any(_owns_listener(proc.pid,p,check_release=True) for p in ports):
                    break
                time.sleep(.025)
            else:
                raise EngineStopError("专用内核的监听端口尚未释放。")
            self._proc=None
        if self._job:
            self._job.close(); self._job=None
        self.port=self._control=0
        if self._home:
            for i in range(15):
                try:
                    self._home.cleanup()
                    self._home=None
                    break
                except PermissionError:
                    if i==14:
                        raise EngineStopError("内核已退出，临时缓存目录仍被占用。") from None
                    time.sleep(.05)
