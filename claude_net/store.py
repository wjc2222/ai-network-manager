"""Local user-bound settings and restricted Clash subscription ingestion."""
from __future__ import annotations

import ctypes
from collections import Counter
from ctypes import wintypes
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import ssl
import sys
import tempfile
import threading
import time
import unicodedata
from urllib.parse import quote, urlencode, urlsplit
from uuid import UUID

import yaml
from yaml.nodes import MappingNode, ScalarNode, SequenceNode

MAX_SUBSCRIPTION = 3 * 1024 * 1024
MAX_STATE = 32 * 1024 * 1024
MAX_TRAFFIC_BYTES = 2**63 - 1
if sys.platform == "darwin":
    from .mac_vault import STATE_MAGIC as _MAGIC, state_seal
else:
    _MAGIC = b"CNM-DPAPI-1\0"
_TAG = "tag:yaml.org,2002:"
_TYPES = {"ss", "vmess", "vless", "trojan", "http", "socks5", "hysteria2"}
_RESERVED = {"DIRECT", "GLOBAL", "REJECT", "REJECT-DROP", "REJECT-NO-DROP", "PASS",
             "COMPATIBLE", "MATCH", "DEFAULT", "DNS", "BLOCK"}


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


def _dpapi(data: bytes, encrypt: bool) -> bytes:
    if os.name != "nt":
        raise OSError("本机存储需要 Windows 当前用户的 DPAPI。")
    library = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    fn = library.CryptProtectData if encrypt else library.CryptUnprotectData
    fn.argtypes = [ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.POINTER(_Blob),
                   ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob)]
    fn.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    src, dst = _Blob(len(buf), buf), _Blob()
    try:
        if not fn(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(dst)):
            raise OSError("当前 Windows 用户无法处理此加密文件，原文件已保留。")
        return ctypes.string_at(dst.pbData, dst.cbData)
    finally:
        ctypes.memset(buf, 0, len(data))
        if dst.pbData:
            ctypes.memset(dst.pbData, 0, dst.cbData)
            kernel.LocalFree(dst.pbData)


_LOGIN_FIELDS = ("password", "passwd", "pwd", "cookie", "cookies", "cookiejar",
                 "sessionkey", "sessionid", "token", "tokens", "authorization",
                 "apikey", "clientsecret", "session", "tokenvalue", "cookieheader",
                 "cookiedata", "accesskey", "passwordhash")
_PASSWORD_PROTOCOLS = {"http", "https", "socks", "socks5", "ss", "trojan", "hysteria2"}


def _no_login_secrets(item, *, path=()):
    """Check field names only. Labels, subscription URLs and proxy values are opaque."""
    if isinstance(item, (list, tuple)):
        for x in item:
            _no_login_secrets(x, path=path)
    elif isinstance(item, dict):
        typ = str(item.get("type", item.get("protocol", ""))).lower()
        endpoint = item.get("server") or item.get("host") or item.get("address")
        proxy_path = path in {("accounts","residential"), ("subscriptions","nodes"),
                              ("nodes",), ("residential",), ("proxy",), ("proxies",)}
        is_proxy = proxy_path and isinstance(endpoint, str) and bool(endpoint.strip())
        for key, val in item.items():
            name = re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", str(key))).casefold()
            if is_proxy and isinstance(val, str) and (
                    (key in {"password", "passwd"} and typ in _PASSWORD_PROTOCOLS)
                    or (key == "obfs-password" and typ == "hysteria2")):
                continue
            if name.endswith(_LOGIN_FIELDS) or name in {"oauth", "oauth2"}:
                raise ValueError("资料库只保存代理认证信息，不能保存应用登录凭据。")
            _no_login_secrets(val, path=path+(key,))


def data_dir() -> Path:
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    return base / "ClaudeNetworkManager"


class Store:
    """A missing store is empty. Existing unreadable data is never reset on load."""

    def __init__(self, path=None):
        filename = "state.enc" if sys.platform == "darwin" else "state.dpapi"
        self.path = Path(path) if path is not None else data_dir() / filename

    def _protect(self, data, encrypt):
        if sys.platform == "darwin":
            return state_seal(data, encrypt, create=encrypt and not self.path.exists())
        return _dpapi(data, encrypt)

    def load(self) -> dict:
        try:
            with self.path.open("rb") as stream:
                blob = stream.read(MAX_STATE + 1)
        except FileNotFoundError:
            return {}
        if len(blob) > MAX_STATE or not blob.startswith(_MAGIC):
            raise ValueError("本机资料库格式有误，原文件已保留。")
        try:
            result = json.loads(self._protect(blob[len(_MAGIC):], False))
            if not isinstance(result, dict):
                raise ValueError()
            _no_login_secrets(result)
            return result
        except (UnicodeError, ValueError):
            raise ValueError("本机资料库内容有误，原文件已保留。") from None

    def save(self, data: dict) -> None:
        if not isinstance(data, dict):
            raise ValueError("资料必须是对象。")
        _no_login_secrets(data)
        try:
            plain = json.dumps(data, ensure_ascii=False, allow_nan=False,
                               separators=(",", ":")).encode("utf-8")
        except (ValueError, TypeError, UnicodeError):
            raise ValueError("资料包含不受支持的值。") from None
        if len(plain) > MAX_STATE - 4096:
            raise ValueError("资料库过大。")
        blob = _MAGIC + self._protect(plain, True)
        if len(blob) > MAX_STATE:
            raise ValueError("资料库过大。")
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(prefix=".cnm-", suffix=".tmp", delete=False,
                                             dir=self.path.parent) as f:
                tmp = Path(f.name)
                f.write(blob)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)


class _LimitedLoader(yaml.SafeLoader):
    def __init__(self, source):
        super().__init__(source)
        self.count = self.level = self.aliases = 0

    def compose_node(self, parent, index):
        self.count += 1
        self.level += 1
        self.aliases += int(self.check_event(yaml.AliasEvent))
        try:
            if self.level > 32 or self.count > 110000 or self.aliases > 1024:
                raise ValueError()
            return super().compose_node(parent, index)
        finally:
            self.level -= 1


def _scalar(n):
    if not isinstance(n, ScalarNode) or n.tag not in {_TAG + t for t in ("str", "int", "bool", "null")}:
        raise ValueError()
    if len(n.value) > 4096:
        raise ValueError()
    return None if n.tag == _TAG + "null" else n.value


def _simple_mapping(n, budget, depth=0):
    if depth > 2 or not isinstance(n, MappingNode) or n.tag != _TAG + "map" or len(n.value) > 35:
        raise ValueError()
    budget[0] -= 1 + len(n.value)
    if budget[0] < 0:
        raise ValueError()
    out = {}
    for k, v in n.value:
        k = _scalar(k)
        if k in out or k == "<<" or not isinstance(k, str):
            raise ValueError()
        if k == "alpn" and depth == 0 and isinstance(v, SequenceNode):
            if v.tag != _TAG + "seq" or len(v.value) != 1:
                raise ValueError()
            out[k] = [_scalar(v.value[0])]
        else:
            out[k] = _simple_mapping(v, budget, depth + 1) if isinstance(v, MappingNode) else _scalar(v)
    return out


def _s(x, maximum=256):
    if not isinstance(x, str) or not x or len(x) > maximum or any(unicodedata.category(c) in {"Cc", "Cs", "Cf"} for c in x):
        raise ValueError()
    return x


def _ip(addr):
    p = ipaddress.ip_address(addr)
    if not p.is_global or p.is_multicast or p.is_reserved or p.is_unspecified or p.is_link_local:
        raise ValueError()
    if p.version == 6 and (p.scope_id or p not in ipaddress.IPv6Network("2000::/3") or p.sixtofour or p.teredo):
        raise ValueError()
    return str(p)


def _host(x):
    x = _s(x, 253)
    if x != x.strip() or any(c in x for c in "/\\@#?%[]"):
        raise ValueError()
    try:
        ipaddress.ip_address(x)
    except ValueError:
        pass
    else:
        return _ip(x)
    try:
        domain = x.rstrip(".").encode("idna").decode("ascii").lower()
    except UnicodeError:
        raise ValueError() from None
    labels = domain.split(".")
    if (len(labels) < 2 or not re.fullmatch(r"(?:[a-z]{2,63}|xn--[a-z0-9-]{2,59})", labels[-1])
            or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels)
            or labels[-1] in {"arpa", "onion", "local", "localhost", "localdomain", "lan", "home",
                               "internal", "private", "test", "invalid", "example", "corp"}):
        raise ValueError()
    return domain


def _bool(v):
    if str(v).lower() not in {"true", "false"}:
        raise ValueError()
    return str(v).lower() == "true"


def _one(v, options):
    if v not in options:
        raise ValueError()
    return v


def _number(v, low, high):
    if not re.fullmatch(r"[0-9]{1,6}", str(v)) or not low <= int(v) <= high:
        raise ValueError()
    return int(v)


_SS = {"aes-128-gcm", "aes-192-gcm", "aes-256-gcm", "chacha20-ietf-poly1305",
       "xchacha20-ietf-poly1305", "2022-blake3-aes-128-gcm", "2022-blake3-aes-256-gcm",
       "2022-blake3-chacha20-poly1305"}


class _Skipped(ValueError):
    """Only constant, non-sensitive UI categories are allowed here."""


def _hy2(d, out):
    if "ports" in d:
        match = re.fullmatch(r"([1-9][0-9]{0,4})-([1-9][0-9]{0,4})", _s(d["ports"]))
        if not match:
            raise _Skipped("Hysteria2 跳端口参数无效")
        low, high = map(int, match.groups())
        if not 1 <= low <= high <= 65535 or high - low > 10000:
            raise _Skipped("Hysteria2 跳端口参数无效")
        out["ports"] = d["ports"]
    if "hop-interval" in d:
        if "ports" not in out:
            raise _Skipped("Hysteria2 跳端口参数无效")
        out["hop-interval"] = _number(d["hop-interval"], 10, 3600)
    if "fingerprint" in d:
        f = _s(d["fingerprint"], 95)
        if not re.fullmatch(r"(?:[\da-fA-F]{64}|(?:[0-9a-fA-F]{2}:){31}[0-9a-fA-F]{2})", f, re.ASCII):
            raise _Skipped("证书指纹无效")
        out["fingerprint"] = f.replace(":", "")
    if "alpn" in d:
        if d["alpn"] != ["h3"]:
            raise _Skipped("Hysteria2 ALPN 不受支持")
        out["alpn"] = ["h3"]
    for k in ("up", "down"):
        if k in d:
            m = re.fullmatch(r"([1-9][0-9]{0,5})(?: ?Mbps)?", _s(d[k]))
            if not m:
                raise _Skipped("Hysteria2 速率无效")
            out[k] = _number(m.group(1), 1, 100000)
    if "obfs" in d or "obfs-password" in d:
        out["obfs"] = _one(d.get("obfs"), {"salamander"})
        out["obfs-password"] = _s(d.get("obfs-password"), 1024)


def _node(d):
    kind = d.get("type")
    if kind not in _TYPES:
        raise _Skipped("协议不受支持")
    if "skip-cert-verify" in d and _bool(d["skip-cert-verify"]):
        raise _Skipped("要求跳过证书校验")
    if "ech-opts" in d:
        raise _Skipped("暂不支持 ECH")
    if set(d) & {"plugin", "plugin-opts", "dialer-proxy", "realm-opts", "certificate",
                 "ca", "private-key", "interface-name", "routing-mark", "name-cert-verify"}:
        raise _Skipped("包含外部依赖或不安全选项")
    if kind == "vless":
        # Some Clash exporters add neutral VMess fields to every UUID node.
        # Only strip known inert placeholders. Active TLS/ECH options stay mandatory.
        if d.get("alterId") in {"0", None}:
            d.pop("alterId", None)
        if d.get("cipher") in {"auto", "", None}:
            d.pop("cipher", None)
        if d.get("encryption") in {"none", "", None}:
            d.pop("encryption", None)
    name = _s(d.get("name"), 150).strip()
    if not name or name.upper() in _RESERVED or "家宽出口" == name or any(c in name for c in ",#()"):
        raise _Skipped("名称无效或被保留")
    common = {"name", "type", "server", "port", "udp"}
    tls = {"tls", "servername", "sni", "skip-cert-verify", "client-fingerprint"}
    transports = {"network", "ws-opts"}
    fields = {"http": {"username", "password"} | tls,
              "socks5": {"username", "password"} | tls,
              "ss": {"cipher", "password"},
              "hysteria2": {"password", "ports", "hop-interval", "sni", "tls", "skip-cert-verify",
                            "fingerprint", "up", "down", "alpn", "obfs", "obfs-password"},
              "vmess": {"uuid", "alterId", "cipher"} | transports | tls,
              "vless": {"uuid", "flow", "reality-opts"} | transports | tls,
              "trojan": {"password"} | transports | tls}
    if set(d) - (common | fields[kind]):
        raise _Skipped("含未支持的配置字段")
    try:
        out = dict(name=name, type=kind, server=_host(d.get("server")), port=_number(d.get("port"), 1, 65535))
    except (ValueError, TypeError):
        raise _Skipped("地址或端口无效或非公网") from None
    for key in ("udp", "tls", "skip-cert-verify"):
        if key in d:
            out[key] = _bool(d[key])
    if out.get("skip-cert-verify") or (kind in {"trojan", "hysteria2"} and out.get("tls") is False):
        raise _Skipped("节点 TLS 设置不安全")
    if "password" in d or kind in {"ss", "trojan", "hysteria2"}:
        out["password"] = _s(d.get("password"), 2048)
    if kind == "hysteria2":
        _hy2(d, out)
    if "username" in d:
        out["username"] = _s(d["username"], 256)
    for k in ("servername", "sni"):
        if k in d:
            out[k] = _host(d[k])
    if "client-fingerprint" in d:
        out["client-fingerprint"] = _one(d["client-fingerprint"], {"chrome", "firefox", "safari",
            "ios", "edge", "android", "random", "randomized", "360", "qq"})
    if kind == "ss":
        out["cipher"] = _one(d.get("cipher"), _SS)
    if kind in {"vmess", "vless"}:
        out["uuid"] = str(UUID(_s(d.get("uuid"), 40)))
    if kind == "vmess":
        out["alterId"] = _number(d.get("alterId", 0), 0, 65535)
        out["cipher"] = _one(d.get("cipher", "auto"), {"auto", "aes-128-gcm", "chacha20-poly1305", "none", "zero"})
    if "flow" in d and d["flow"]:
        out["flow"] = _one(d["flow"], {"xtls-rprx-vision"})
    if "reality-opts" in d:
        r = d["reality-opts"]
        if (not isinstance(r, dict) or set(r) - {"public-key", "short-id"}
                or not re.fullmatch("[A-Za-z0-9_-]{43}", r.get("public-key", ""))
                or not re.fullmatch("(?:[A-Fa-f0-9]{2}){0,8}", r.get("short-id", "")) or not out.get("tls")):
            raise ValueError()
        out["reality-opts"] = dict(r)
    if "network" in d:
        out["network"] = _one(d["network"], {"tcp", "ws"})
    if "ws-opts" in d:
        ws = d["ws-opts"]
        if out.get("network") != "ws" or not isinstance(ws, dict) or set(ws) - {"path", "headers"}:
            raise ValueError()
        path = _s(ws.get("path", "/"), 2048)
        if not path.startswith("/") or path.startswith("//") or "\\" in path or " " in path:
            raise ValueError()
        out["ws-opts"] = {"path": path}
        if "headers" in ws:
            h = ws["headers"]
            if not isinstance(h, dict) or set(h) != {"Host"}:
                raise ValueError()
            out["ws-opts"]["headers"] = {"Host": _host(h["Host"])}
    return out


def _catalog_label(item, ordinal):
    # No YAML construction for display-only rows. Only copy plain labels,
    # never preserve arbitrary fields, proxy parameters, raw errors, or links.
    safe = {"name": f"未命名节点 {ordinal}", "type": "未知"}
    if isinstance(item, MappingNode):
        for k, value in item.value:
            if not isinstance(k, ScalarNode) or k.value not in safe or not isinstance(value, ScalarNode):
                continue
            try:
                text = _s(value.value, 256).strip()
            except ValueError:
                continue
            if k.value == "type":
                if re.fullmatch(r"[A-Za-z0-9_+-]{1,24}", text):
                    safe["type"] = text.lower()
            elif (text and "://" not in text and not re.search(r"(?i)(?:password|token|secret|uuid)=|\S+:\S+@", text)):
                from .model import node_label
                safe["name"] = node_label(text, safe["name"])
    return safe


def parse_subscription_report(raw_bytes: bytes, *, catalog=None) -> tuple[list[dict], dict[str, int]]:
    """Return imported nodes plus aggregate, non-sensitive skip counts. No network IO."""
    if not isinstance(raw_bytes, bytes) or not 0 < len(raw_bytes) <= MAX_SUBSCRIPTION:
        raise ValueError("订阅为空或超过 3 MiB 限制。")
    try:
        doc = yaml.compose(raw_bytes.decode("utf-8-sig"), Loader=_LimitedLoader)
        if not isinstance(doc, MappingNode) or doc.tag != _TAG + "map":
            raise ValueError()
        seqs = [v for k, v in doc.value if isinstance(k, ScalarNode) and k.value == "proxies"]
        if (len(seqs) != 1 or not isinstance(seqs[0], SequenceNode)
                or seqs[0].tag != _TAG + "seq" or len(seqs[0].value) > 4096):
            raise ValueError()
        nodes, counts, reasons, budget = {}, Counter(), Counter(), [160000]
        ordered = []
        for number, item in enumerate(seqs[0].value, 1):
            if budget[0] < 0:
                raise ValueError()
            try:
                n = _node(_simple_mapping(item, budget))
            except (TypeError, ValueError) as exc:
                reason = str(exc) if isinstance(exc, _Skipped) else "节点字段或认证格式无效"
                reasons[reason] += 1
                if catalog is not None:
                    ordered.append(dict(_catalog_label(item, number), unavailable=reason))
                continue
            key = unicodedata.normalize("NFKC", n["name"]).casefold()
            counts[key] += 1
            nodes[key] = n
            if catalog is not None:
                ordered.append(dict(name=n["name"], type=n["type"], key=key))
        if budget[0] < 0:
            raise ValueError()
        result = [node for name, node in nodes.items() if counts[name] == 1]
        duplicate_count = sum(c for c in counts.values() if c > 1)
        if duplicate_count:
            reasons["名称重复"] = duplicate_count
        if catalog is not None:
            indices = {k: i for i, k in enumerate(k for k in nodes if counts[k] == 1)}
            for entry in ordered:
                key = entry.pop("key", None)
                if key in indices:
                    entry["index"] = indices[key]
                elif key is not None:
                    entry["unavailable"] = "名称重复"
            catalog.extend(ordered)
        return result, dict(reasons)
    except (yaml.YAMLError, ValueError, UnicodeError, RecursionError):
        raise ValueError("无法导入。请提供含有受支持、名称唯一、安全节点的 UTF-8 Clash YAML。") from None


def parse_subscription(raw_bytes: bytes) -> list[dict]:
    nodes, _ = parse_subscription_report(raw_bytes)
    if not nodes:
        raise ValueError("没有符合要求的代理节点。请检查协议、证书校验及节点名称。")
    return nodes


def _proxy_address(explicit):
    if explicit is None and sys.platform == "darwin":
        from .mac_proxy import download_proxy
        try:
            explicit = download_proxy()
        except (ValueError, OSError):
            raise ValueError("系统没有可用的本机 HTTP 代理。可勾选「仅本次直接下载」或导入本地 YAML。") from None
    if explicit is None:
        if os.name != "nt":
            raise ValueError("请指定本机 HTTP 代理，或导入本地 YAML。")
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\Internet Settings") as k:
                if not winreg.QueryValueEx(k, "ProxyEnable")[0]:
                    raise ValueError()
                value = winreg.QueryValueEx(k, "ProxyServer")[0]
            if "=" in value:
                found = dict(p.strip().split("=", 1) for p in value.split(";") if "=" in p)
                value = found.get("https") or found.get("http")
                if not value:
                    raise ValueError()
            explicit = value if "://" in value else "http://" + value
        except (ValueError, OSError, TypeError):
            raise ValueError("系统没有可用的本机 HTTP 代理。可勾选「仅本次直接下载」或导入本地 YAML。") from None
    try:
        p = urlsplit(explicit)
        address = "127.0.0.1" if p.hostname == "localhost" else str(ipaddress.ip_address(p.hostname))
        if (p.scheme != "http" or not ipaddress.ip_address(address).is_loopback or not p.port
                or p.username is not None or p.password is not None or p.path not in {"", "/"}
                or p.query or p.fragment):
            raise ValueError()
        return address, p.port
    except (ValueError, TypeError, AttributeError):
        raise ValueError("下载仅支持明确的本机回环 HTTP 代理。") from None


def _subscription_metadata(header):
    """Allow only unambiguous numeric fields from a single provider header."""
    if not isinstance(header, str) or len(header) > 4096 or any(c in header for c in ",\r\n"):
        return {}
    fields = {}
    for part in header.split(";"):
        key, _, raw = part.partition("=")
        key = key.strip().lower()
        if key not in ("expire", "upload", "download", "total"):
            continue
        raw = raw.strip()
        pattern = r"[0-9]{9,10}" if key == "expire" else r"[0-9]{1,19}"
        fields[key] = int(raw) if key not in fields and re.fullmatch(pattern, raw) else None
    result = {}
    expiry = fields.get("expire")
    if expiry is not None and 946684800 <= expiry <= 4102444799:
        result["expiry"] = expiry
    upload, download = fields.get("upload"), fields.get("download")
    if upload is not None and download is not None and upload + download <= MAX_TRAFFIC_BYTES:
        result["used_bytes"] = upload + download
    total = fields.get("total")
    if total is not None and 0 < total <= MAX_TRAFFIC_BYTES:
        result["total_bytes"] = total
    return result


def _subscription_expiry(header):
    return _subscription_metadata(header).get("expiry")


def _direct_addresses(host, port, deadline):
    # getaddrinfo has no timeout. A late lookup can never initiate a connection.
    answers = []
    def resolve():
        try:
            answers.extend(socket.getaddrinfo(host, port, type=socket.SOCK_STREAM))
        except OSError:
            pass

    worker = threading.Thread(target=resolve, daemon=True)
    worker.start()
    worker.join(max(0, deadline - time.monotonic()))
    if worker.is_alive() or not answers:
        raise ValueError()
    # Reject mixed public/private answers before opening any socket.
    return tuple(dict.fromkeys(_ip(answer[4][0]) for answer in answers))


def _direct_socket(addresses, port, deadline):
    # Try another validated address only before a TCP connection is established.
    # TLS errors and HTTP responses never result in another request.
    for index, address in enumerate(addresses):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        family = socket.AF_INET6 if ":" in address else socket.AF_INET
        raw = None
        try:
            raw = socket.socket(family, socket.SOCK_STREAM)
            raw.settimeout(min(4 if index+1 < len(addresses) else 8, remaining))
            raw.connect((address, port))
        except OSError:
            if raw is not None:
                raw.close()
            continue
        return raw
    raise ValueError()


def _https_get(proxy, target_ip, tls_name, port, path, limit, deadline, accept, *, metadata=None):
    # Both transports use a verified public literal. Preserve the original TLS identity.
    # A deadline forcibly unblocks even a peer slowly streaming CONNECT/HTTP headers.
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ValueError()
    conn = http.client.HTTPConnection(tls_name, port, timeout=min(8, remaining))
    conn.auto_open = 0  # A closed proxy tunnel must never trigger a direct reconnect.
    if proxy is None:
        addresses = (target_ip,) if isinstance(target_ip, str) else target_ip
        raw = _direct_socket(addresses, port, deadline)
    else:
        raw = socket.create_connection(proxy, timeout=min(8, remaining))
    active = [raw]
    def interrupt():
        try:
            active[0].shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
    timer = threading.Timer(max(0.01, deadline - time.monotonic()), interrupt)
    timer.daemon = True
    timer.start()
    try:
        if proxy is None:
            raw.settimeout(min(8, max(.01, deadline - time.monotonic())))
        else:
            literal = f"[{target_ip}]" if ":" in target_ip else target_ip
            hostport = f"{literal}:{port}"
            raw.sendall(f"CONNECT {hostport} HTTP/1.1\r\nHost: {hostport}\r\n\r\n".encode("ascii"))
            response = http.client.HTTPResponse(raw, method="CONNECT")
            try:
                response.begin()
                if response.status != 200:
                    raise ValueError()
            finally:
                response.close()
        wrapped = ssl.create_default_context().wrap_socket(raw, server_hostname=tls_name,
                                                            do_handshake_on_connect=False)
        active[0] = wrapped
        conn.sock = wrapped
        if time.monotonic() >= deadline:
            raise ValueError()
        wrapped.do_handshake()
        conn.request("GET", path, headers={"Accept": accept, "Accept-Encoding": "identity",
                     "User-Agent": "Clash/AI-Network-Manager", "Connection": "close"})
        with conn.getresponse() as res:
            if res.status != 200 or res.getheader("Content-Encoding", "identity").lower() != "identity":
                raise ValueError()
            size = res.getheader("Content-Length")
            if size is not None and (not size.isdecimal() or int(size) > limit):
                raise ValueError()
            body = res.read(limit + 1)
            if (not body or len(body) > limit or (size is not None and len(body) != int(size))
                    or time.monotonic() >= deadline):
                raise ValueError()
            if metadata is not None:
                metadata.update(_subscription_metadata(res.getheader("Subscription-Userinfo")))
            return body
    finally:
        timer.cancel()
        conn.close()
        raw.close()


def _subscription_target(url):
    _s(url, 8192)
    if url != url.strip() or "\\" in url:
        raise ValueError()
    p = urlsplit(url)
    if p.scheme != "https" or p.username is not None or p.password is not None or p.fragment or not p.hostname:
        raise ValueError()
    if "[" in p.netloc and not re.fullmatch(r"\[[0-9a-fA-F:.]+\](?::[0-9]+)?", p.netloc):
        raise ValueError()
    host = _host(p.hostname)
    port = p.port if p.port is not None else 443
    if not 1 <= port <= 65535:
        raise ValueError()
    return p, host, port


def fetch_subscription(url, proxy=None, *, metadata=None, direct=False) -> bytes:
    """Fetch HTTPS through a local HTTP proxy unless explicitly direct for this call.

    Resolve with Cloudflare DoH through that proxy, or the system resolver for
    a direct request. Pin a public IP. Never redirect or switch transports.
    """
    if metadata is not None:
        for key in ("expiry", "used_bytes", "total_bytes"):
            metadata.pop(key, None)
    if type(direct) is not bool or (direct and proxy is not None):
        raise ValueError("请仅选择一种订阅下载方式。")
    local = None if direct else _proxy_address(proxy)
    if not direct and local is None:
        raise ValueError("系统没有可用的本机 HTTP 代理。")
    try:
        p, host, port = _subscription_target(url)
        path = quote(p.path or "/", safe="/:@!$&'()*+,;=-._~%") + (
            "?" + quote(p.query, safe="/?:@!$&'()*+,;=-._~%") if p.query else "")
        deadline = time.monotonic() + 20
        try:
            target_ip = str(ipaddress.ip_address(host))
        except ValueError:
            target_ip = None
        if target_ip is None and direct:
            target_ip = _direct_addresses(host, port, deadline)
        elif target_ip is None:
            addrs = []
            for qtype, rr in (("A", 1), ("AAAA", 28)):
                payload = _https_get(local, "1.1.1.1", "cloudflare-dns.com", 443,
                    "/dns-query?" + urlencode({"name": host, "type": qtype}),
                    65536, deadline, "application/dns-json")
                reply = json.loads(payload)
                if reply.get("Status") != 0:
                    raise ValueError()
                for a in reply.get("Answer", []):
                    if a.get("type") == rr:
                        addrs.append(_ip(a["data"]))
                if addrs:
                    break
            if not addrs:
                raise ValueError()
            target_ip = addrs[0]
        return _https_get(local, target_ip, host, port, path, MAX_SUBSCRIPTION, deadline,
                          "text/yaml, application/yaml, text/plain, */*", metadata=metadata)
    except (ValueError, OSError, http.client.HTTPException, KeyError, TypeError, AttributeError, OverflowError):
        if direct:
            raise ValueError("订阅直连下载失败。请检查 HTTPS 地址及其可达性，或导入本地 YAML。") from None
        raise ValueError("订阅下载失败。请检查本机代理、HTTPS 地址及其可达性，或导入本地 YAML。") from None
