"""Network and diagnostics views over the existing account and session data."""
from copy import deepcopy
from .catalog_rows import masked_names, node_positions
from ipaddress import IPv4Address

from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget

from .dialogs import safe_alias
from .model import by_id, candidates, fingerprint, node_label, unique_nodes, validate_fixed_route
from .proxy_pages import protocol, selection_scope
from .subscription_view import subscription_board
from .theme import button, card, divider, icon_label, label, row


def residential_groups(state):
    """Keep endpoints with different credentials or expected exits distinct."""
    groups = {}
    for a in state["accounts"]:
        if a.get("residential") and a.get("route") != "subscription":
            key = fingerprint({"residential": a["residential"], "expected": a["expected"]})
            groups.setdefault(key, []).append(a)
    return groups


def reuse_residential(state, scope, key):
    sources = residential_groups(state).get(key)
    account = by_id(state["accounts"], state["selected"])
    if not sources or not account or scope != selection_scope(state) or account in sources:
        raise ValueError("账号或家宽代理已变化，请重新选择。")
    source = sources[0]
    try:
        ip = IPv4Address(source["expected"])
        if not ip.is_global or ip.is_multicast:
            raise ValueError
    except ValueError:
        raise ValueError("请先核对家宽代理的预期出口。") from None
    # Keep the target's subscription, pin, aliases, per-account settings and rules.
    route = "chain" if account.get("sub") else "residential"
    updated = dict(account, route=route, residential=deepcopy(source["residential"]),
                   expected=str(ip), last="")
    for k in ("exit_check", "route_samples"):
        updated.pop(k, None)
    # Automatic selection can skip an invalid candidate, but needs one viable path.
    error = ValueError("没有可用的线路。")
    for node in candidates(updated, by_id(state["subscriptions"], updated["sub"])):
        try:
            validate_fixed_route(updated, node)
            break
        except ValueError as exc:
            error = exc
    else:
        raise error
    state["accounts"][state["accounts"].index(account)] = updated


def _tabs(entries, active, switch):
    tabs = QHBoxLayout()
    tabs.setSpacing(6)
    for key, text, glyph in entries:
        b = button(text, "quiet", lambda _, k=key: switch(k), glyph)
        b.setObjectName("hubTab_" + str(key))
        b.setCheckable(True)
        b.setChecked(key == active)
        b.setStyleSheet("""
            QPushButton {border:1px solid #d6deef;border-radius:9px;padding:2px 10px;
                background:#fbfcff;color:#435575;font-size:14px;}
            QPushButton:hover {background:#ebeff9;}
            QPushButton:pressed {background:#d6e2ff;}
            QPushButton:checked {background:#e7eaff;border-color:#b4bdf5;color:#3e47b7;font-weight:650;}
            QPushButton:focus {border-color:#8a9deb;}
        """)
        tabs.addWidget(b)
    tabs.addStretch()
    return tabs


def _step(glyph, title, text):
    block = QFrame()
    block.setObjectName("routeStep")
    ink, bg = {"box": ("#4e58c9", "#eff1ff"), "layers": ("#7045bc", "#f5f0ff"),
               "home": ("#b5632f", "#fff4e9"), "globe": ("#10796a", "#e8f7f3")}[glyph]
    block.setStyleSheet(f"QFrame#routeStep {{background:{bg};border-radius:12px;}}")
    stack = QVBoxLayout(block)
    stack.setContentsMargins(12, 11, 12, 12)
    stack.setSpacing(7)
    caption = label(title, "sub")
    caption.setStyleSheet(f"color:{ink};font-weight:600;")
    stack.addLayout(row(icon_label(glyph, ink, 18), caption, None))
    value = label(text, "value")
    value.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    value.setWordWrap(True)
    stack.addWidget(value)
    return block


class _ResidentialGrid(QWidget):
    """Reflow cards without fixing the height of multi-account lists."""
    def __init__(self, cards):
        super().__init__()
        self.cards = cards
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(14)
        self.columns = 0
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Maximum)
        self.reflow()

    def resizeEvent(self, event):
        self.reflow()
        super().resizeEvent(event)

    def reflow(self):
        columns = min(len(self.cards), 3, max(1, (self.width() + 14) // 444))
        if self.columns == columns:
            return
        self.columns = columns
        for i in range(3):
            self.grid.setColumnStretch(i, int(i < columns))
        for i, widget in enumerate(self.cards):
            self.grid.addWidget(widget, i // columns, i % columns)


class NetworkHub:
    def _can_edit_route(self):
        return not (self.session.active or self.busy or self.route_token or self.pending_account
                    or self.closing or self.mode in ("up", "testing", "stopping", "stop_failed"))

    def network_hub(self):
        page = self.navindex
        self.layout.setSpacing(12 if page == 5 else 14)
        a = self.selected()
        if page == 6:
            action = button("导入订阅", "primary", self.sub_form, "add")
        elif page == 11:
            action = button("配置家宽" if a else "添加账号", "primary",
                            lambda: self.account_form(existing=a), "gear" if a else "add")
        elif page == 5 and a:
            action = button("编辑线路", "primary", lambda: self.account_form(existing=a), "gear")
        else:
            action = None
        if action:
            action.setEnabled(self._can_edit_route())
        self.heading("网络配置", action)
        tabs = _tabs(((5, "我的线路", "route"), (6, "Clash 订阅", "layers"),
                                     (11, "家宽代理", "home"), (4, "高级设置", "gear")),
                                    4 if page == 3 else page, self.goto)
        if page == 6:
            scan = button("扫描中…" if self.scanning else "扫描本机", "secondary", lambda: self.scan_subscriptions(), "scan")
            scan.setObjectName("scanSubscriptions")
            scan.setToolTip("重新扫描 Clash Verge 本机订阅和流量信息")
            scan.setEnabled(self._can_edit_route())
            tabs.addWidget(scan)
        self.layout.addLayout(tabs)
        if page == 5:
            self._my_route(a)
        elif page == 6:
            self.clash_config()
        elif page == 11:
            self._residential_list(a)
        else:
            preview = button("配置预览", fn=self._show_config, ic="list")
            preview.setEnabled(bool(a))
            self.layout.addLayout(row(button("连接管理" if page == 4 else "返回规则",
                                             fn=lambda: self.goto(3 if page == 4 else 4),
                                             ic="swap" if page == 4 else "back"),
                                      button("运行日志", fn=self.log_dialog, ic="clock"),
                                      preview, None))
            if page == 3:
                self.connections()
            else:
                self.rules()

    def subscriptions(self):
        if self.scan_message:
            note = label(self.scan_message, "sub")
            note.setWordWrap(True)
            self.layout.addWidget(note)
        if self.busy and not (self.proxy_testing or self.testing_env or self.speed_busy):
            self.textcard("正在读取订阅", "完成后会列出可用节点。")
        elif not self.state["subscriptions"]:
            self.textcard("暂无订阅", "可导入 HTTPS 订阅链接或本地 YAML，也可读取 Clash Verge 已有订阅。")
        if self.state["subscriptions"]:
            subscription_board(self)

    def _account_label(self, account):
        fallback = f'账号 {self.state["accounts"].index(account)+1:02d}'
        if getattr(self, "discreet", False):
            return fallback
        return safe_alias(account["name"], fallback)[:20]

    def _my_route(self, a):
        if not a:
            self.textcard("创建第一条线路", "添加账号后，可选择订阅节点、家宽代理或两者组合。",
                          button("添加账号", "primary", self.account_form, "add"))
            return
        kind = a.get("route", "chain")
        sub = by_id(self.state["subscriptions"], a["sub"])
        w, v = card(10)
        v.setContentsMargins(18, 12, 18, 12)
        mode = {"chain": "订阅前置 + 家宽", "subscription": "仅订阅", "residential": "仅家宽"}[kind]
        v.addLayout(row(label(self._account_label(a), "section"), None, label(mode, "flag")))
        steps = [_step("box", "起点", "受管应用")]
        if kind != "residential":
            active = a.get("last") if self.mode == "up" else ""
            fp = active or a.get("front")
            nodes = unique_nodes(sub["nodes"]) if sub else []
            selected = "自动选择" if nodes else "暂无节点"
            if fp:
                selected = "节点已变更"
                for i, node in enumerate(nodes, 1):
                    if fingerprint(node) == fp:
                        name = a.get("front_alias") or node["name"]
                        position = node_positions(sub).get(name, i)
                        selected = f"节点 {position:02d}"
                        if not masked_names(self):
                            selected = node_label(name, selected)[:14]
                        break
            steps.append(_step("layers", "订阅前置" if kind == "chain" else "订阅出口", selected))
        if kind != "subscription":
            steps.append(_step("home", "家宽出口", protocol(a["residential"])))
        steps.append(_step("globe", "目标", "公网服务"))
        path = QHBoxLayout()
        path.setSpacing(5)
        for i, step in enumerate(steps):
            if i:
                path.addWidget(icon_label("arrow", "#8191bc", 17))
            path.addWidget(step, 1)
        v.addLayout(path)
        verify = button("检查出口 IP", fn=self.check_exit, ic="scan")
        verify.setEnabled(self.can_probe_exit(a["id"]))
        exit_text = "预期出口  " + self.ip_text(a["expected"]) if a["expected"] else "双点核对出口"
        details = button("配置预览", "quiet", self._show_config, "list")
        v.addLayout(row(label(exit_text, "sub"), None, details, verify))
        self.layout.addWidget(w)
        if kind != "residential":
            self.proxies(embedded=True)
        else:
            self.textcard("家宽免前置", "当前线路直接连接家宽代理。可在家宽代理页查看和复用已有配置。",
                          button("查看家宽代理", fn=lambda: self.goto(11), ic="home"))

    def _residential_list(self, account):
        groups = residential_groups(self.state)
        scope = selection_scope(self.state)
        self.layout.addWidget(label(f"已绑定家宽  {len(groups)}", "section"))
        if not groups:
            self.textcard("暂无家宽代理", "配置账号时，选择「订阅前置 + 家宽」或「家宽免前置」并填写家宽资料。")
            return
        note = label(f"当前账号为 {self._account_label(account)}。复用会复制家宽资料，后续修改仅影响各自账号。", "sub")
        note.setWordWrap(True)
        self.layout.addWidget(note)
        cards = []
        for i, (key, accounts) in enumerate(groups.items(), 1):
            current = account in accounts
            source = account if current else accounts[0]
            proxy = source["residential"]
            w, v = card(9)
            title = row(icon_label("home", "#465eda"), label(f"家宽代理 {i:02d}", "section"),
                        label(protocol(proxy), "sub"), None)
            if current:
                title.addStrut(36)
                title.addWidget(label("当前账号已绑定", "flag"))
            else:
                use = button("复用到当前账号", fn=lambda _, k=key: self._reuse_residential(scope, k), ic="copy")
                use.setEnabled(self._can_edit_route())
                title.addWidget(use)
            v.addLayout(title)
            v.addWidget(label(f"绑定账号  {len(accounts)} 个", "sub"))
            for bound in accounts:
                alias = label(self._account_label(bound), "value")
                alias.setWordWrap(True)
                mode = "家宽免前置" if bound.get("route") == "residential" else "订阅前置 + 家宽"
                v.addLayout(row(alias, None, label(mode, "sub")))
            v.addStretch()
            v.addWidget(divider())
            edit = button("编辑绑定账号", "quiet", lambda _, a=source: self.account_form(existing=a), "gear")
            edit.setEnabled(self._can_edit_route())
            edit.setToolTip("编辑 " + self._account_label(source) + " 的配置")
            v.addLayout(row(label("预期出口  " + self.ip_text(source["expected"]), "value"), None, edit))
            cards.append(w)
        self.layout.addWidget(_ResidentialGrid(cards))

    def _reuse_residential(self, scope, key):
        if not self._can_edit_route() or scope != selection_scope(self.state):
            return
        a = self.selected()
        detail = "保留当前订阅作为前置。" if a["sub"] else "继续使用家宽免前置。"
        if not self.ask("将此家宽的连接资料和预期出口复制到当前账号？" + detail +
                        "原账号不变，当前账号需重新验证出口。") or not self._can_edit_route():
            return
        if self.save(lambda state: reuse_residential(state, scope, key)):
            self.clear_evidence()
            self.log("当前账号已更新家宽配置，请重新验证线路。")
            self.draw()

    def environment_hub(self):
        self.layout.setSpacing(14)
        tab = getattr(self, "environment_tab", "checks")
        run = None
        if tab == "checks":
            run = button("检测中…" if self.testing_env else "重新检测" if self.last_env else "开始检测",
                         "primary", self.run_env, "pulse")
            run.setEnabled(not (self.busy or self.pending_account or self.closing or
                                self.mode in ("stopping", "stop_failed", "testing")))
        self.heading("环境检测", run)

        def switch(key):
            self.environment_tab = key
            self.draw()

        tabs = _tabs((("checks", "检测结果", "scan"), ("sites", "网站检测", "globe")), tab, switch)
        tabs.addWidget(button("排障指南", "quiet", lambda: self.open_guide("checks"), "forward"))
        self.layout.addLayout(tabs)
        self.environment(sites=tab == "sites")
