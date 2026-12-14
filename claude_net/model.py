"""Account data and subscription selection. No process or global proxy changes."""
import hashlib
import ipaddress
import json
import os
import re
import uuid
from pathlib import Path
from urllib.parse import urlsplit,unquote
from . import engine
from .targets import TARGETS
from .entitlements import validate_times
from .account_labels import clean_tags
from .route_trends import sanitize_samples
from .reminders import validate_reminders

ROUTE_LABELS={"chain":"订阅前置 + 家宽","subscription":"仅用订阅","residential":"家宽免前置"}
CHECK_RESULTS = {"passed", "mismatch", "failed", "interrupted"}


def valid_exit_check(record):
    return (
        isinstance(record, dict) and set(record) == {"at", "result"}
        and type(record["at"]) is int and 946684800 <= record["at"] < 4102444800
        and isinstance(record["result"], str) and record["result"] in CHECK_RESULTS
    )


def route_of(a):
    route=a.get("route","chain")
    if not isinstance(route,str) or route not in ROUTE_LABELS:
        raise ValueError("不支持的线路模式。")
    return route


def parse_residential_line(raw,selected_protocol="HTTPS"):
    """Accept an explicitly pasted vendor record. Never put the record in an error."""
    value=raw.strip()
    try:
        if not value or len(value)>4096 or any(ord(c)<32 for c in value):raise ValueError()
        if "://" in value:
            u=urlsplit(value)
            typ=u.scheme.upper()
            if u.path not in ("","/") or u.query or u.fragment:raise ValueError()
            host=u.hostname;port=u.port;user=unquote(u.username or "");pwd=unquote(u.password or "")
        else:
            typ=selected_protocol
            m=re.fullmatch(r"(\[[0-9a-fA-F:]+\]|[^:\s]+):(\d{1,5}):([^:\s]+):(.+)",value)
            if not m:raise ValueError()
            host,port,user,pwd=m.groups();port=int(port)
        if typ not in ("HTTPS","HTTP","SOCKS5") or not host or not port or not 1<=port<=65535 or not user or not pwd:
            raise ValueError()
        if any(ord(c)<32 for c in (user+pwd)):raise ValueError()
        return typ,host,port,user,pwd
    except (TypeError,ValueError):
        raise ValueError("无法识别。请使用「地址:端口:用户名:密码」或含认证的 HTTP、HTTPS、SOCKS5 地址。") from None


def uid():
    return uuid.uuid4().hex


def profile_root():
    return Path(os.environ["LOCALAPPDATA"]) / "ClaudeNetworkManager" / "profiles"


def clean_label(text):
    text = str(text).strip()
    if not 1 <= len(text) <= 80 or any(ord(c) < 32 for c in text):
        raise ValueError("名称应为 1 至 80 个可显示字符。")
    return text


def fingerprint(node):
    material = {k:v for k,v in node.items() if k != "name"}
    return hashlib.sha256(json.dumps(material, sort_keys=True, ensure_ascii=True, separators=(",",":")).encode()).hexdigest()


def node_label(name, default="节点"):
    """Keep subscription spelling, including flags and ordinary @ suffixes."""
    if (not isinstance(name, str) or not name.strip() or "://" in name
            or re.search(r"[\x00-\x1f\x7f-\x9f\u2028-\u202e\u2066-\u2069]", name)
            or re.search(r"[^\s:@]+:[^\s@]+@\S+|:\d{1,5}:[^\s:]+:\S+"
                         r"|\b(?:token|password|passwd|pwd|secret|api[_-]?key)\s*[:=]\s*\S+", name, re.I)):
        return default
    return name[:150]


def node_alias(nodes, fp, alias=""):
    """A name disambiguates identical routes but never identifies a route alone."""
    if alias == "":
        return ""
    if not fp or not isinstance(alias, str):
        raise ValueError("节点名称无效，请重新选择。")
    names = {n["name"] for n in nodes if fingerprint(n) == fp}
    if alias not in names:
        raise ValueError("节点名称已变更，请重新选择。")
    return alias if len(names) > 1 else ""


def validate_fixed_route(account, node):
    """Build the same topology as startup before accepting a manual pin. No I/O."""
    try:
        engine._config(node, account["residential"], 0, account.get("blocked", []),
                       route=route_of(account))
    except engine.EngineError as exc:
        raise ValueError(str(exc)) from None


def read_state(store):
    d = store.load()
    if not isinstance(d,dict) or d.get("v",1) != 1:
        raise ValueError("本机资料版本不兼容。")
    for k in ("accounts","subscriptions"):
        if not isinstance(d.setdefault(k, []),list):
            raise ValueError("本机资料不完整。")
    d.setdefault("selected","")
    d.setdefault("v",1)
    validate_owners(d)
    for account in d["accounts"]:
        if route_of(account) == "residential":
            account.setdefault("sub", "")
        if not valid_exit_check(account.get("exit_check")):
            account.pop("exit_check", None)
        for key, sanitize in (("tags", clean_tags), ("route_samples", sanitize_samples)):
            if key in account:
                account[key] = sanitize(account[key])
    return d


def validate_owners(state):
    """Refuse ambiguous data rather than repairing IDs and changing profile ownership."""
    accounts = state["accounts"]
    subs = state["subscriptions"]
    for rows in (accounts, subs):
        ids = set()
        for row in rows:
            key = row.get("id") if isinstance(row, dict) else None
            if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{32}", key) or key in ids:
                raise ValueError("账号或订阅标识无效或重复，已阻止使用混淆的资料。")
            ids.add(key)
    if "pending_front" in state:
        _validate_pending_front(state, state["pending_front"])
    for a in accounts:
        validate_times(a.get("service_times",{}))
        saved=a.get("service_targets",{})
        if not isinstance(saved,dict) or any(not isinstance(v,str) or v not in TARGETS or TARGETS[v].service!=k for k,v in saved.items()):
            raise ValueError("账号的应用选择无效。")
        route=route_of(a)
        if route=="residential":
            if any(a.get(k) for k in ("sub","front","last")):
                raise ValueError("免前置账号不能绑定订阅节点。")
        elif a.get("sub") not in ids:
            raise ValueError("找不到账号绑定的订阅，已拒绝自动改用其他线路。")
        if route=="subscription" and a.get("residential") is not None:
            raise ValueError("仅订阅账号不能携带家宽资料。")
        if "route" in a and route!="subscription" and not a.get("residential"):
            raise ValueError("请核对家宽资料。")
    validate_reminders(state)
    if state["selected"] not in ([a["id"] for a in accounts] or [""]):
        raise ValueError("当前账号标识无效，请检查本机配置。")
    for a in [state,*accounts]:
        if a.get("web_browser","Edge") not in ("Chrome","Edge"):
            raise ValueError("账号的浏览器设置无效。")
        if not isinstance(a.get("target","desktop"),str) or a.get("target","desktop") not in TARGETS or a.get("interval",60) not in (30,60,120,300):
            raise ValueError("账号的启动设置无效。")


def by_id(rows, value):
    return next((row for row in rows if row["id"] == value),None)


def _validate_pending_front(state, pending):
    if state["accounts"]:
        raise ValueError("已有账号，请直接为账号选择节点。")
    if not isinstance(pending, dict) or set(pending) - {"front_alias"} != {"sub", "front"}:
        raise ValueError("预选前置资料不完整。")
    sub = by_id(state["subscriptions"], pending["sub"])
    if not sub or not sub.get("nodes"):
        raise ValueError("预选的订阅不存在或没有可用节点。")
    fp = pending["front"]
    if not isinstance(fp, str) or (fp and not any(fingerprint(n) == fp for n in sub["nodes"])):
        raise ValueError("预选的前置节点已失效，请重新选择。")
    return node_alias(sub["nodes"], fp, pending.get("front_alias", ""))


def set_pending_front(state, sub_id, fp, alias=""):
    """Remember the first account's draft choice without creating an account."""
    pending = {"sub": sub_id, "front": fp}
    if alias != "":
        pending["front_alias"] = alias
    if not _validate_pending_front(state, pending):
        pending.pop("front_alias", None)
    state["pending_front"] = pending


def account_dir(a):
    if not re.fullmatch(r"[0-9a-f]{32}",a["id"]):
        raise ValueError("无效的账号目录标识。")
    return profile_root() / a["id"]


def _residential(kind,server,port,user,pwd):
    server=server.strip()
    if not server or len(server)>253 or any(c in server for c in "/@?# \\\t\r\n") or server.endswith(".local"):
        raise ValueError("请单独填写家宽服务器域名或 IP，不含协议、账号和端口。")
    try:
        addr=ipaddress.ip_address(server.strip("[]"))
    except ValueError:
        if "." not in server or not re.fullmatch(r"[A-Za-z0-9.-]+",server) or re.fullmatch(r"[0-9.]+",server):
            raise ValueError("家宽服务器须为公网 IP 或完整域名。")
    else:
        if not addr.is_global or addr.is_multicast:
            raise ValueError("家宽落地应为公网地址。")
    if kind not in ("HTTP","HTTPS","SOCKS5") or not 1<=int(port)<=65535:
        raise ValueError("请核对协议和端口。")
    if bool(user)!=bool(pwd):
        raise ValueError("请同时填写用户名和密码，或将两项留空。")
    node={"name":"Residential","type":"socks5" if kind=="SOCKS5" else "http","server":server,"port":int(port)}
    if kind=="HTTPS": node["tls"]=True
    if user: node.update(username=user,password=pwd)
    return node


def make_account(name,sub,kind,server,port,user,pwd,expected, fixed="", existing=None,*,route="chain"):
    name=clean_label(name)
    route_of({"route":route})
    if route=="residential":
        sub=fixed=""
    elif not sub:
        raise ValueError("请先在 Clash 配置中导入订阅，或选择家宽免前置。")
    node=None if route=="subscription" else _residential(kind,server,port,user,pwd)
    ip=expected.strip()
    if ip or route!="subscription":
        try:
            ip=ipaddress.IPv4Address(ip)
            if not ip.is_global or ip.is_multicast:raise ValueError()
        except ValueError:raise ValueError("请填写有效的固定公网 IPv4 出口。") from None
    previous=existing or {}
    remember=bool(sub) and previous.get("sub")==sub and route_of(previous)==route
    prefs={k:existing[k] for k in ("target","interval","web_browser","service_times","service_targets") if existing and k in existing}
    account = {**prefs,"route":route,"id":existing["id"] if existing else uid(), "name":name,"sub":sub,"front":fixed,
            "residential":node,"expected":str(ip),"blocked":list((existing or {}).get("blocked",[])),
            "last":previous.get("last","") if remember else ""}
    if tags := clean_tags(previous.get("tags")):
        account["tags"] = tags
    if (route_of(previous) == route
            and all(account[k] == previous.get(k) for k in ("sub", "residential", "expected"))
            and fixed == previous.get("front", "")):
        if valid_exit_check(previous.get("exit_check")):
            account["exit_check"] = dict(previous["exit_check"])
        if samples := sanitize_samples(previous.get("route_samples")):
            account["route_samples"] = samples
    return account


def unique_nodes(nodes):
    """Keep the first alias per actual route, in subscription order."""
    unique = {}
    for node in nodes:
        unique.setdefault(fingerprint(node), node)
    return list(unique.values())


def candidates(a, sub):
    route=route_of(a)
    if route=="residential":return [None]
    if not sub: raise ValueError("该账号绑定的订阅不存在。")
    rows=sub["nodes"]
    if a.get("front"):
        rows=[n for n in rows if fingerprint(n)==a["front"]]
        if not rows: raise ValueError("固定的节点已消失或参数已更改，请重新选择。")
        return [next((n for n in rows if n["name"] == a.get("front_alias")), rows[0])]
    unique=unique_nodes(rows)
    if not unique: raise ValueError("没有可用前置。" if route=="chain" else "没有可用订阅节点。")
    return sorted(unique, key=lambda n: fingerprint(n)!=a.get("last",""))


def replace_subscription(state,sub_id,nodes):
    if not nodes: raise ValueError("订阅没有受支持的节点。")
    aliases = {}
    for node in nodes:
        aliases.setdefault(fingerprint(node), set()).add(node["name"])
    pending = state.get("pending_front")
    if pending and pending["sub"] == sub_id and pending["front"] and pending["front"] not in aliases:
        raise ValueError("更新会移除预选的固定前置，已保留原订阅。请先改选节点或切换为自动。")
    for a in state["accounts"]:
        if a["sub"]==sub_id and a.get("front") and a["front"] not in aliases:
            raise ValueError("更新会移除账号绑定的固定节点，已保留原订阅。请先编辑该账号。")
    sub=by_id(state["subscriptions"],sub_id)
    if not sub: raise ValueError("订阅已不存在。")
    old_names = {}
    for node in sub["nodes"]:
        old_names.setdefault(fingerprint(node), node["name"])
    for binding in [pending, *state["accounts"]]:
        if binding and binding.get("sub") == sub_id and binding.get("front"):
            fp = binding["front"]
            old = binding.pop("front_alias", old_names.get(fp))
            if len(aliases[fp]) > 1 and old in aliases[fp]:
                binding["front_alias"] = old
    # Duplicate aliases do not change candidate order. A surviving pinned node
    # is independent of other additions/removals in its subscription.
    new_order = list(aliases)
    if new_order != list(dict.fromkeys(fingerprint(n) for n in sub["nodes"])):
        for account in state["accounts"]:
            if account["sub"] == sub_id and not account.get("front"):
                account.pop("exit_check", None)
                account.pop("route_samples", None)
    sub["nodes"]=nodes


def verge_profiles():
    # Only enumerate profile references; never print metadata, URL or node secrets.
    import yaml
    base=Path(os.environ.get("APPDATA",""))/"io.github.clash-verge-rev.clash-verge-rev"
    index=base/"profiles.yaml"
    if not index.is_file() or index.stat().st_size>1_000_000: return []
    out=[]
    for it in (yaml.safe_load(index.read_bytes()) or {}).get("items",[]):
        if it.get("type") not in ("remote","local"): continue
        name=str(it.get("file",""))
        if not re.fullmatch(r"[\w.-]+\.ya?ml",name,re.I): continue
        path=(base/"profiles"/name).resolve()
        if path.parent!=(base/"profiles").resolve() or not path.is_file(): continue
        label=str(it.get("name") or "Clash 订阅")
        if "://" in label or "/" in label or "@" in label: label="Clash 订阅"
        out.append((label[:70],str(path)))
    return out
