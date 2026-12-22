"""Per-account route selection, isolated measurements and read-only Clash information."""
from __future__ import annotations

from copy import deepcopy
from .catalog_rows import masked_names, node_positions
from pathlib import Path
import sys
import threading
import time

import psutil
import yaml
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QFileDialog, QHeaderView,
                               QLineEdit, QPlainTextEdit, QSizePolicy, QTableWidget, QTableWidgetItem, QVBoxLayout)

from . import engine, store
from .dialogs import safe_alias
from .model import (by_id, candidates, fingerprint, unique_nodes, set_pending_front,
                    node_alias, node_label, validate_fixed_route)
from .theme import Choice, button, card, divider, icon_label, label, row, search_box


_PROTOCOLS = {"ss": "SS", "vmess": "VMess", "vless": "VLESS", "trojan": "Trojan",
              "hysteria2": "Hysteria2", "socks5": "SOCKS5", "http": "HTTP", "https": "HTTPS"}


def protocol(n):
    if n.get("type") == "http" and n.get("tls") is True:
        return "HTTPS"
    return _PROTOCOLS.get(n.get("type"), "未知")


def _context(a):
    return fingerprint({"route": a.get("route", "chain"),
                        **{k: a.get(k) for k in ("id", "sub", "expected", "residential", "blocked")}})


def _options(account):
    options = {"blocked": account.get("blocked", [])}
    route = account.get("route", "chain")
    if route not in ("chain", "subscription", "residential"):
        raise ValueError("线路类型无效，请重新配置。")
    if route != "chain":
        options["route"] = route
    return options


def _bound_node(state, owner, sub_id, fp):
    a = by_id(state["accounts"], owner)
    s = by_id(state["subscriptions"], sub_id)
    if (not a or not s or a["sub"] != sub_id or state["selected"] != owner
            or a.get("route") == "residential"):
        raise ValueError("账号或订阅已切换，请重新选择。")
    node = next((n for n in s["nodes"] if fingerprint(n) == fp), None)
    if fp and not node:
        raise ValueError("所选节点已变更，请重新选择。")
    return a, node


def bind_front(state, owner, sub_id, fp, alias=""):
    a, _ = _bound_node(state, owner, sub_id, fp)
    alias = node_alias(by_id(state["subscriptions"], sub_id)["nodes"], fp, alias)
    a.pop("front_alias", None)
    if alias:
        a["front_alias"] = alias
    if a.get("front", "") != fp:
        a.pop("exit_check", None)
        a.pop("route_samples", None)
    a["front"] = fp
    a["last"] = ""


def selection_scope(state):
    a = by_id(state["accounts"], state["selected"])
    if not a:
        return ("", fingerprint(state.get("pending_front", {})))
    return (_context(a), a.get("front", ""), a.get("front_alias", ""))


def select_node(state, scope, sid, fp, *, alias="", rebind=False):
    """Apply one selection to a save transaction. Browsing never reaches here."""
    if selection_scope(state) != scope:
        raise ValueError("账号或线路已更改，请重新选择。")
    a = by_id(state["accounts"], state["selected"])
    if not a:
        set_pending_front(state, sid, fp, alias)
        return
    sub = by_id(state["subscriptions"], sid)
    if not sub or not sub["nodes"]:
        raise ValueError("请重新选择有效订阅。")
    route = a.get("route", "chain")
    changing = a.get("sub") != sid or route == "residential"
    if changing and not (rebind and fp):
        raise ValueError("请先确认更换订阅或启用前置。")
    if fp:
        node = next((n for n in sub["nodes"] if fingerprint(n) == fp and (not alias or n["name"] == alias)), None)
        if not node:
            raise ValueError("所选节点已变更，请重新选择。")
        validate_fixed_route(dict(a, route="chain") if route == "residential" else a, node)
    if changing:
        a["sub"] = sid
        if route == "residential":
            a["route"] = "chain"
        a.pop("exit_check", None)
        a.pop("route_samples", None)
    bind_front(state, a["id"], sid, fp, alias)


class PendingCore(RuntimeError):
    def __init__(self, core):
        self.core = core
        super().__init__("测试内核尚未确认退出。")


def measure_route(a, n, cancel):
    """Time the two HTTPS exit checks together, excluding core startup and shutdown."""
    core = None
    try:
        if cancel.is_set():
            return "已取消", None
        core = engine.Engine(engine.find_core(), n, a["residential"], a["expected"], **_options(a))
        core.start()
        if cancel.is_set():
            return "已取消", None
        begin = time.perf_counter()
        proof = core.verify()
        ms = max(1, round((time.perf_counter() - begin) * 1000))
        if cancel.is_set():
            return "已取消", None
        expected = a["expected"]
        matches = bool(expected) and proof.get("ip") == expected
        if a.get("route") == "subscription" and expected == "":
            try:
                matches = bool(engine._public_ipv4(proof.get("ip")))
            except ValueError:
                matches = False
        if (proof.get("ok") is True and matches
                and len(set(proof.get("probes", []))) >= 2):
            return "双点一致", ms
        return "出口未核实", None
    except engine.EngineStopError:
        if core is not None:
            failed, core = core, None
            raise PendingCore(failed) from None
        return "验证失败", None
    except Exception:
        return "验证失败", None
    finally:
        if core is not None:
            try:
                core.stop()
            except Exception:
                raise PendingCore(core) from None


def _clash_listener(processes, ip, port):
    def matches(conn):
        return (conn.status == psutil.CONN_LISTEN and conn.laddr and conn.laddr.port == port
                and conn.laddr.ip in {ip, "::" if ":" in ip else "0.0.0.0"})

    if sys.platform == "darwin":
        # macOS restricts system-wide socket inspection to privileged users.
        for pid, name in processes.items():
            if name in {"verge-mihomo", "verge-mihomo-alpha", "mihomo", "clash"}:
                try:
                    if any(matches(c) for c in psutil.Process(pid).net_connections(kind="tcp")):
                        return True
                except (psutil.Error, OSError):
                    continue
        return False
    return any(matches(c) and processes.get(c.pid) in {
        "verge-mihomo.exe", "verge-mihomo-alpha.exe", "mihomo.exe", "clash.exe"}
        for c in psutil.net_connections(kind="tcp"))


def clash_status():
    """Use process names and TCP listener ownership only. No controller credentials or traffic."""
    try:
        core = engine.core_label()
    except (OSError, engine.EngineError):
        core = "未找到兼容内核"
    try:
        processes = {p.pid: (p.info.get("name") or "").lower()
                     for p in psutil.process_iter(["name"])}
        names = {"clash-verge", "clash verge"} if sys.platform == "darwin" else {"clash-verge.exe"}
        gui = any(name in names for name in processes.values())
    except (psutil.Error, OSError):
        gui, processes = None, {}
    running = "运行中" if gui else ("未检测到进程" if gui is False else "进程未核实")
    local = "未检测到固定回环代理"
    try:
        ip, port = store._proxy_address(None)
        who = _clash_listener(processes, ip, port)
        local = f"本机端口 {port} · " + ("Clash 正在监听" if who else "监听归属未核实")
    except (OSError, ValueError, psutil.Error):
        pass
    return running, core, local


def config_preview(account, subscription, active_port=0):
    """Produce a non-runnable report from allowlisted values, never a copy of live YAML."""
    route = account.get("route", "chain")
    # A residential-only preview never inspects any subscription, even if
    # the user has other accounts that do bind one.
    node = None if route == "residential" else candidates(account, subscription)[0]
    cfg = engine._config(node, account["residential"], active_port, **_options(account))
    exit_name, resolver = ("Subscription", "订阅节点 DoH") if route == "subscription" else ("Residential", "家宽 DoH")
    if route == "subscription":
        path = {"节点协议": protocol(node), "连接顺序": ["应用", "订阅节点"]}
    elif route == "residential":
        path = {"家宽协议": protocol(account["residential"]), "连接顺序": ["应用", "家宽出口"]}
    else:
        path = {"前置协议": protocol(node), "家宽协议": protocol(account["residential"]),
                "连接顺序": ["应用", "前置", "家宽出口"]}
    dns = cfg["dns"]
    # Never serialize arbitrary inbound credentials, node fields, rules, controller or DNS URLs.
    public_rules = [x for x in cfg["rules"] if x in {
        "NETWORK,UDP,REJECT", "IP-CIDR6,::/0,REJECT,no-resolve", "MATCH," + exit_name}]
    summary = {
        "状态": "当前专用线路" if active_port else "下次启动的首选方案",
        "模式": "rule" if cfg["mode"] == "rule" else "未核实",
        "本机 HTTP 端口": int(active_port) if active_port else "启动时动态分配",
        "允许局域网连接": bool(cfg["allow-lan"]),
        "TUN": bool(cfg["tun"]["enable"]),
        **path,
        "DNS": {"模式": "redir-host" if dns.get("enhanced-mode") == "redir-host" else "其他",
                "遵循路由规则": bool(dns.get("respect-rules")),
                "常规查询": resolver if any(x.endswith("#" + exit_name) for x in dns.get("nameserver", []))
                            else "未核实",
                "上游解析": "独立引导" if dns.get("proxy-server-nameserver") else "未核实"},
        "账号拦截条目数": len(account.get("blocked", [])),
        "基础规则": public_rules,
    }
    return "# 脱敏摘要，仅供核对，不能作为 Clash 配置导入。\n" + yaml.safe_dump(
        summary, allow_unicode=True, sort_keys=False, default_flow_style=False)


class ProxyPages:
    def choose_node(self, scope, sid, fp, alias=""):
        if not self.stopped() or self.closing:
            return
        a = self.selected()
        changing = bool(a and (a.get("sub") != sid or a.get("route") == "residential"))
        if changing:
            action = {"residential": "启用订阅前置，保留家宽出口",
                      "subscription": "更换订阅并固定出口节点，保留原出口 IP 校验设置"}.get(
                          a.get("route"), "更换前置订阅，保留家宽出口")
            if not self.ask(f"为当前账号{action}？") or not self.stopped():
                return
        if self.save(lambda d: select_node(d, scope, sid, fp, alias=alias, rebind=changing)):
            self.clear_evidence()
            self._proxy_view_scope = None
            self.log("已保存首个账号的线路预选。" if not a else
                     "当前账号已固定节点，下次启动时生效。" if fp else "当前账号已恢复自动选择。")
            self.draw()

    @property
    def proxy_testing(self):
        job = getattr(self, "_proxy_job", None)
        return bool(job and not job[2].is_set())

    def cancel_proxy_test(self):
        if not self.proxy_testing:
            return False
        self._proxy_job[1].set()
        return True

    def _bind_proxy(self, owner, sub_id, fp):
        if not self.stopped():
            return
        def apply(state):
            account, node = _bound_node(state, owner, sub_id, fp)
            if node:
                validate_fixed_route(account, node)
            bind_front(state, owner, sub_id, fp)
        if self.save(apply):
            self.clear_evidence()
            role = "节点" if self.selected().get("route") == "subscription" else "前置"
            self.log(f"当前账号已固定{role}。" if fp else f"当前账号已恢复自动选择{role}。")
            self.draw()

    def _measure_proxy(self, owner, sub_id, fp):
        if not self.stopped() or not fp or self.proxy_testing:
            return
        try:
            a, n = deepcopy(_bound_node(self.state, owner, sub_id, fp))
        except ValueError as e:
            self.warn(str(e))
            return
        key = (_context(a), fp)
        cancel, finished = threading.Event(), threading.Event()
        self._proxy_job = (key, cancel, finished)

        def job():
            try:
                return measure_route(a, n, cancel)
            finally:
                finished.set()

        def done(value):
            if cancel.is_set():
                value = ("已取消", None)
            if not hasattr(self, "_proxy_times"):
                self._proxy_times = {}
            self._proxy_times[key] = value
            status, elapsed = value
            kind = "节点测试" if a.get("route") == "subscription" else "整链测试"
            self.log(f"{kind}{status}" + (f"，双点共 {elapsed} ms。" if elapsed else "。"))

        try:
            self.task(job, done)
        except Exception:
            finished.set()
            raise

    def measure_batch(self, scope, sid, fingerprints):
        """Confirm and test only the current account's bound nodes, one core at a time."""
        if not self._can_edit_route() or self.proxy_testing or scope != selection_scope(self.state):
            return
        a = self.selected()
        if not a or a["sub"] != sid or a.get("route") == "residential":
            return
        requested = set(fingerprints)
        sub = by_id(self.state["subscriptions"], sid)
        if not requested or not sub:
            return
        nodes = {fingerprint(n): n for n in unique_nodes(sub["nodes"])}
        if not requested.issubset(nodes):
            self.warn("节点已变更，请重新选择。")
            return
        routes = deepcopy([(fp, n) for fp, n in nodes.items() if fp in requested])
        account = deepcopy(a)
        role = "节点" if account.get("route") == "subscription" else "前置与家宽的组合"
        if not self.ask(f"依次测试筛选结果中的 {len(routes)} 条独立线路（{role}）？"
                        "每条线路会访问两个 HTTPS 出口探测点，记录合计耗时。测试不会更改节点选择。"):
            return
        current = by_id(self.state["subscriptions"], sid)
        if (not self._can_edit_route() or scope != selection_scope(self.state) or not current
                or not requested.issubset(map(fingerprint, current["nodes"]))):
            return
        cancel, finished = threading.Event(), threading.Event()
        progress = {"total": len(routes), "count": 0}
        self._proxy_job = (progress, cancel, finished)

        def job():
            results = {}
            try:
                for fp, node in routes:
                    if cancel.is_set():
                        break
                    try:
                        validate_fixed_route(account, node)
                    except ValueError:
                        result = ("验证失败", None)
                    else:
                        result = measure_route(account, node, cancel)
                    if cancel.is_set():
                        break
                    results[scope[0], fp] = result
                    progress["count"] = len(results)
                return results
            finally:
                finished.set()

        def done(results):
            if scope != selection_scope(self.state):
                return
            if not hasattr(self, "_proxy_times"):
                self._proxy_times = {}
            self._proxy_times.update(results)
            passed = sum(ms is not None for status, ms in results.values())
            status = "已取消" if cancel.is_set() else "完成"
            self.log(f"批量测速{status}，已测 {len(results)} 条，双点一致 {passed} 条。")

        try:
            self.task(job, done)
        except Exception:
            finished.set()
            raise

    def proxies(self, *, embedded=False):
        a = self.selected()
        if not a:
            self.heading("代理")
            self.textcard("先添加一个账号", "可使用订阅节点、家宽代理，或通过订阅节点连接家宽。",
                          button("添加账号", "primary", self.account_form, "add"))
            return
        editable = self._can_edit_route() if embedded else not self.session.active and not self.busy and not self.proxy_testing
        kind = a.get("route", "chain")
        subscription_only = kind == "subscription"
        role = "节点" if subscription_only else "前置"
        if not embedded:
            edit = button({"residential": "编辑家宽", "subscription": "更换订阅"}.get(kind, "更换家宽或订阅"),
                          fn=lambda: self.account_form(existing=a))
            edit.setEnabled(editable)
            self.heading("代理", edit)
        if kind == "residential":
            w, v = card(11)
            v.addLayout(row(label(safe_alias(a["name"], "当前账号")[:22], "section"),
                            None, label("仅家宽", "flag")))
            v.addLayout(row(label(f'{protocol(a["residential"])} 家宽', "sub"), None,
                            label("预期出口  " + self.ip_text(a["expected"]), "value")))
            verify = button("检查出口 IP", "primary", self.check_exit, "refresh")
            verify.setEnabled(not self.busy and not self.proxy_testing and self.mode in ("idle", "failed", "up"))
            v.addLayout(row(button("预览与导出", "quiet", self._show_config), None, verify))
            self.layout.addWidget(w)
            return
        sub = by_id(self.state["subscriptions"], a["sub"])
        if not sub or not sub["nodes"]:
            self.textcard(f"缺少可用{role}", "请编辑账号并重新绑定可用订阅。")
            return
        private = masked_names(self)
        owner, sid = a["id"], a["sub"]
        scope = _context(a)
        nodes = unique_nodes(sub["nodes"])
        if a.get("front_alias"):
            nodes = [candidates(a, sub)[0] if fingerprint(n) == a.get("front") else n for n in nodes]
        positions = node_positions(sub)
        options = [(fingerprint(n), f"节点 {positions[n['name']]:02d}" if private else node_label(n["name"]), protocol(n))
                   for n in nodes]
        context = (scope, private)
        if getattr(self, "_proxy_view_scope", None) != context:
            self._proxy_view_scope = context
            self._proxy_view = {"query": "", "type": "", "fp": a.get("front") or a.get("last", "")}
        view = self._proxy_view
        active = a.get("last", "") if self.mode == "up" else ""
        if not embedded:
            w, v = card(7)
            mode = f"固定{role}" if a.get("front") else f"自动选择{role}"
            glyph = icon_label("route", "#596ab1", 19)
            glyph.setFixedSize(34, 34)
            glyph.setAlignment(Qt.AlignCenter)
            glyph.setStyleSheet("background:#eef1fd;border-radius:10px;")
            v.addLayout(row(glyph, label(safe_alias(a["name"], "当前账号")[:22], "section"), None, label(mode, "flag")))
            if subscription_only:
                exit_label = "预期出口  " + self.ip_text(a["expected"]) if a["expected"] else "双点核对出口"
                route = label("仅订阅  ·  " + exit_label, "sub")
            else:
                route = label(f'{protocol(a["residential"])} 家宽  ·  {self.ip_text(a["expected"])}', "sub")
            subtitle = "已绑定订阅" if private else safe_alias(sub["name"], "当前订阅")[:18]
            v.addLayout(row(route, None, label(f"{subtitle}  ·  {len(nodes)} 个节点", "sub")))
            self.layout.addWidget(w)

        w, v = card(9)
        v.setContentsMargins(18, 12, 18, 12)
        query = search_box()
        query.setObjectName("proxySearch")
        query.setClearButtonEnabled(True)
        query.setPlaceholderText("搜索节点编号" if private else "搜索节点名称")
        query.setMaxLength(100)
        query.setText(view["query"])
        filt = Choice()
        filt.setObjectName("proxyProtocol")
        filt.setFixedWidth(140)
        filt.addItem("全部协议", "")
        for typ in sorted({r[2] for r in options}):
            filt.addItem(typ, typ)
        filt.setCurrentIndex(max(0, filt.findData(view["type"])))
        heading = label("订阅节点" if subscription_only else "前置节点", "section")
        if embedded:
            mode = "已固定" if a.get("front") else "自动选择"
            index = self.state["subscriptions"].index(sub) + 1
            name = f"订阅 {index:02d}" if private else safe_alias(sub["name"], "当前订阅")[:10]
            v.addLayout(row(heading, label(f"{name}  ·  {len(nodes)} 条  ·  {mode}", "sub"), None,
                            button("查看订阅", "quiet", lambda: self.goto(6), "forward")))
        else:
            v.addWidget(heading)
        tools = row(query, filt)
        tools.setStretch(0, 1)
        v.addLayout(tools)
        table = QTableWidget(0, 4)
        table.setObjectName("proxyNodes")
        table.setHorizontalHeaderLabels(["节点", "协议", "状态", "双点验证耗时"])
        table.verticalHeader().hide()
        table.verticalHeader().setDefaultSectionSize(36)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setShowGrid(False)
        table.setAlternatingRowColors(True)
        table.setStyleSheet("""
            QTableWidget#proxyNodes {border:1px solid #dce3ef;border-radius:9px;
                background:#fff;alternate-background-color:#f7f9fd;color:#2b3a53;
                selection-background-color:#e8ecfc;selection-color:#334b8d;}
            QTableWidget#proxyNodes::item {border:0;padding:1px 8px;}
            QTableWidget#proxyNodes QHeaderView::section {
                background:#eff3fb;color:#52617a;border:0;border-bottom:1px solid #dce3ef;
                font-weight:600;padding:6px 8px;}
        """)
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        head = table.horizontalHeader()
        head.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        head.setSectionResizeMode(0, QHeaderView.Stretch)
        for col, width in ((1, 92), (2, 94), (3, 132)):
            head.setSectionResizeMode(col, QHeaderView.Fixed)
            table.setColumnWidth(col, width)
        table.setMinimumHeight(118)
        table.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
        v.addWidget(table, 1)
        notice = label("", "sub")
        notice.setWordWrap(True)
        v.addWidget(notice)
        auto = button("恢复自动", "quiet", lambda: self._bind_proxy(owner, sid, ""))
        auto.setEnabled(editable and bool(a.get("front")))
        pin = button(f"固定{role}", "primary", lambda: self._bind_proxy(owner, sid, view["fp"]))
        test = button("测试节点" if subscription_only else "测试整条线路",
                      fn=lambda: self._measure_proxy(owner, sid, view["fp"]), ic="pulse")
        if self.proxy_testing:
            test = button("取消测试", fn=self.cancel_proxy_test)
        v.addWidget(divider());v.addLayout(row(auto, None, test, pin))
        self.layout.addWidget(w, 1)
        visible = []

        def select():
            index = table.currentRow()
            fp = visible[index][0] if 0 <= index < len(visible) else ""
            view["fp"] = fp
            pin.setEnabled(bool(fp) and editable and a.get("front") != fp)
            test.setEnabled(self.proxy_testing or (editable and bool(fp)))
            status, ms = getattr(self, "_proxy_times", {}).get((scope, fp), ("", None))
            if self.proxy_testing:
                text = "正在使用独立内核验证两个出口探测点。测试结束后将关闭该内核。"
            elif self.session.active:
                text = f"请先停止当前线路，再更换或测试{role}。"
            elif not fp:
                text = "没有匹配的节点，请调整搜索条件。"
            elif ms is not None:
                text = f"两个探测点的出口一致，合计 {ms} ms。"
            elif status:
                text = "已取消测试。" if status == "已取消" else "未通过双点验证，请核对线路配置。"
            else:
                text = "耗时为依次访问两个 HTTPS 探测点的总时间。"
            notice.setText(text)

        def fit_table():
            w.setMaximumHeight(w.minimumSizeHint().height() - table.minimumHeight() + table.maximumHeight())

        def populate(*_):
            view.update(query=query.text(), type=filt.currentData())
            target = view["query"].strip().casefold()
            visible[:] = [r for r in options if (not view["type"] or view["type"] == r[2])
                          and target in r[1].casefold()]
            table.blockSignals(True)
            table.clearContents()
            table.setRowCount(len(visible))
            table.setMaximumHeight(max(118, 41 + 36 * len(visible)))
            chosen = 0
            for i, (fp, name, typ) in enumerate(visible):
                if fp == view["fp"]:
                    chosen = i
                state = "使用中" if fp == active else "已固定" if fp == a.get("front") else "候选"
                key = (scope, fp)
                status, ms = getattr(self, "_proxy_times", {}).get(key, ("未测试", None))
                value = f"{ms} ms" if ms is not None else status
                if self.proxy_testing and self._proxy_job[0] == key:
                    value = "验证中"
                for j, text in enumerate((name, typ, state, value)):
                    table.setItem(i, j, QTableWidgetItem(text))
            if visible:
                table.setCurrentCell(chosen, 0)
                table.selectRow(chosen)
            table.blockSignals(False)
            select()
            fit_table()

        query.textChanged.connect(populate)
        filt.currentIndexChanged.connect(populate)
        table.itemSelectionChanged.connect(select)
        populate()
        # Final control sizes are available once the page inherits the window theme.
        QTimer.singleShot(0, w, fit_table)

    def _show_config(self):
        a = self.selected()
        if not a:
            self.warn("请先添加账号并配置线路。")
            return
        try:
            text = config_preview(a, by_id(self.state["subscriptions"], a["sub"]),
                                  self.port if self.mode == "up" else 0)
        except (ValueError, KeyError, TypeError, engine.EngineError):
            self.warn("当前线路无法生成配置，请检查账号的线路设置。")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("专用内核 · 脱敏配置")
        dlg.resize(545, 510)
        body = QVBoxLayout(dlg)
        body.setContentsMargins(22, 18, 22, 20)
        body.setSpacing(12)
        box = QPlainTextEdit(text)
        box.setReadOnly(True)
        body.addWidget(box)

        def export():
            path, _ = QFileDialog.getSaveFileName(dlg, "导出脱敏摘要", "AI专用配置.txt", "文本 (*.txt)")
            if not path:
                return
            try:
                target = Path(path)
                if target.suffix.lower() != ".txt":
                    target = target.with_name(target.name + ".txt")
                with target.open("x", encoding="utf-8-sig") as f:
                    f.write(text)
            except FileExistsError:
                self.warn("文件已存在，请使用新的文件名。")
                return
            except (OSError, ValueError):
                self.warn("无法保存脱敏摘要。")
                return
            self.log("已导出专用内核的脱敏配置摘要。")
            dlg.accept()

        body.addLayout(row(None, button("关闭", fn=dlg.reject), button("导出摘要", "primary", export)))
        dlg.exec();dlg.deleteLater()

    def clash_config(self):
        self.subscriptions()
        self.core_status()

    def core_status(self):
        if not hasattr(self, "_clash_snapshot"):
            self._clash_snapshot = clash_status()

        def refresh():
            self._clash_snapshot = clash_status()
            self.draw()

        running, core, port = self._clash_snapshot
        w, v = card(8)
        preview = button("预览与导出", "quiet", self._show_config)
        preview.setEnabled(bool(self.selected()))
        v.addLayout(row(label("管理器专用内核", "section"), None, button("重新检测", "quiet", refresh), preview))
        v.addLayout(row(label("Mihomo 内核", "sub"), None, label(core, "value")))
        endpoint = f"本机 HTTP 端口 {self.port}" if self.mode == "up" and self.port else "未启动"
        v.addLayout(row(label("规则模式  ·  仅监听本机", "sub"), None, label(endpoint, "value")))
        note = label("管理器独立启动内核，不修改 Clash Verge 的订阅、系统代理和 TUN 设置。", "sub")
        note.setWordWrap(True)
        v.addWidget(note)
        self.layout.addWidget(w)
        w, v = card(8)
        v.addWidget(label("本机代理（可选）", "section"))
        v.addLayout(row(label("Clash Verge 客户端", "sub"), None, label(running, "value")))
        v.addLayout(row(label("系统代理", "sub"), None, label(port, "value")))
        self.layout.addWidget(w)
