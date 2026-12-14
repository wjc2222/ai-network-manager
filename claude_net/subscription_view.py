"""The Clash page browses local imports. Only explicit clicks bind or test a route."""
from datetime import datetime
from html import escape
from math import ceil

from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QAbstractButton, QGridLayout, QMessageBox, QProgressBar, QSizePolicy,
                               QWidget)

from .dialogs import safe_alias
from .model import by_id, fingerprint, node_label, unique_nodes
from .proxy_pages import protocol, selection_scope
from .reminders import subscription_expiry_button
from .subscription_stats import describe_subscription_stats
from .theme import Choice, button, card, icon, icon_label, label, row, search_box

_PAGE = 60


class CardGrid(QWidget):
    """A bounded set of accessible buttons. Reflow within the main scroll area."""
    def __init__(self, name, width):
        super().__init__()
        self.setObjectName(name)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(10)
        self.tile_width = width
        self.items = []
        self.columns = 0

    def replace(self, items):
        for old in self.items:
            self.grid.removeWidget(old)
            old.hide()
            old.deleteLater()
        self.items = items
        self.reflow(True)

    def resizeEvent(self, event):
        self.reflow()
        super().resizeEvent(event)

    def reflow(self, force=False):
        cols = min(4, max(1, (self.width()+10) // (self.tile_width+10)))
        if not force and cols == self.columns:
            return
        self.columns = cols
        for i in range(4):
            self.grid.setColumnStretch(i, int(i < cols))
        for i, widget in enumerate(self.items):
            self.grid.addWidget(widget, i // cols, i % cols)
            widget.show()
        rows = ceil(len(self.items) / cols)
        self.setFixedHeight((self.items[0].height()+10)*rows-10 if rows else 0)


class Tile(QAbstractButton):
    def __init__(self, key, title, chosen, height, activate):
        super().__init__()
        self.setObjectName(key)
        self.title = title
        self.setAccessibleName(title)
        self.setCheckable(True)
        self.setChecked(chosen)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setFixedHeight(height)
        self.clicked.connect(activate)

    def nextCheckState(self):
        # Wait for confirmation and a successful atomic save before showing a check.
        pass

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            if not event.isAutoRepeat():
                self.click()
            return
        super().keyPressEvent(event)

    @staticmethod
    def text_at(p, x, y, width, text, size=12, color="#65748f", bold=False, right=False):
        f = QFont(p.font())
        f.setPixelSize(size)
        f.setWeight(QFont.DemiBold if bold else QFont.Normal)
        p.setFont(f)
        p.setPen(QColor(color))
        fm = p.fontMetrics()
        shown = fm.elidedText(text, Qt.ElideRight, max(0, width))
        p.drawText(x, y, max(0, width), 22, Qt.AlignVCenter |
                   (Qt.AlignRight if right else Qt.AlignLeft), shown)
        return fm.horizontalAdvance(shown)

    def paintEvent(self, event):
        selected = self.isChecked()
        hover = self.underMouse() and self.isEnabled()
        bg = "#dee7ff" if self.isDown() else "#edf2ff" if selected else "#f9fbff" if hover else "#ffffff"
        edge = "#3856c4" if self.hasFocus() else "#8299ed" if selected else "#aab9e2" if hover else "#dce3ef"
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setBrush(QColor(bg))
            p.setPen(QPen(QColor(edge), 2 if self.hasFocus() else 1))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 11, 11)
            if selected:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor("#536ed1"))
                p.drawRoundedRect(QRectF(1, 12, 3, self.height()-24), 1.5, 1.5)
            self.contents(p)


class SubscriptionTile(Tile):
    def __init__(self, sub, index, chosen, private, activate):
        super().__init__(f"subscriptionCard_{index}", safe_alias(sub["name"], f"订阅 {index+1}"),
                         chosen, 104, activate)
        self.stats = describe_subscription_stats(sub)
        self.source = "远程订阅" if private and sub.get("source") == "url" else self.stats.host
        self.count = f'{len(sub["nodes"])} 个节点'
        expiry = sub.get("expiry")
        self.due = ""
        if expiry:
            stamp = datetime.fromtimestamp(expiry).date() if type(expiry) is int else expiry
            self.due = f"{stamp} 到期"
        self.updated = self.stats.updated[5:] if self.stats.updated != "暂无记录" else ""
        self.usage = self.stats.usage if self.stats.usage != "未提供" else "暂无流量数据"
        lines = [self.title, self.source, self.count, self.usage, self.due,
                 "更新于 " + self.stats.updated if self.updated else ""]
        self.setToolTip("<qt>" + "<br>".join(escape(x) for x in lines if x) + "</qt>")
        self.setAccessibleDescription("，".join(x for x in lines[1:] if x))

    def contents(self, p):
        w = self.width()-30
        accent = "#3c55ae" if self.isChecked() else "#202e48"
        self.text_at(p, 15, 9, w-77, self.title, 15, accent, True)
        self.text_at(p, 15, 9, w, self.count, 12, "#5269a6", True, True)
        self.text_at(p, 15, 35, w-(94 if self.updated else 0), self.source)
        self.text_at(p, 15, 35, w, self.updated, right=True)
        self.text_at(p, 15, 59, w-(106 if self.due else 0), self.usage, color="#475978")
        self.text_at(p, 15, 59, w, self.due, right=True)
        percent = self.stats.percent
        if percent is not None:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#dfe6f7"))
            p.drawRoundedRect(QRectF(15, 87, w, 4), 2, 2)
            if percent:
                p.setBrush(QColor("#5975d8" if percent < 90 else "#cc812e"))
                p.drawRoundedRect(QRectF(15, 87, w*percent/100, 4), 2, 2)


class NodeTile(Tile):
    def __init__(self, index, title, tags, chosen, using, activate):
        super().__init__("nodeAuto" if index < 0 else f"nodeCard_{index}", title, chosen, 76, activate)
        self.tags = tags
        self.using = using
        self.test = None
        state = "使用中" if using else "已选择" if chosen else ""
        self.setAccessibleDescription("，".join([*tags, state]))
        self.setToolTip("<qt>" + escape(title) + "</qt>")

    def add_test(self, action, status, ms, enabled, chain):
        value = f"{ms} ms" if ms else {"验证失败": "失败", "出口未核实": "未通过",
                                       "验证中": "验证中"}.get(status, "测试")
        tint = ("#15836a" if ms < 800 else "#4169c7" if ms < 2000 else "#b36a22") if ms else (
            "#aa5147" if value in {"失败", "未通过"} else "#5169ac")
        b = self.test = button(value, "quiet", action, "pulse")
        b.setParent(self)
        b.setEnabled(enabled)
        b.setObjectName(self.objectName() + "_test")
        b.setAccessibleName(("测试整条线路 " if chain else "测试节点 ") + self.title)
        b.setToolTip(("经此前置连接家宽" if chain else "经此节点访问公网") +
                     "，显示两个 HTTPS 出口探测点的合计耗时。测试不会更改选择。")
        b.setStyleSheet(f"QPushButton {{font-size:12px;color:{tint};min-height:22px;padding:0 4px;"
                        "font-family:'Segoe UI Variable','Segoe UI','Noto Sans SC','Microsoft YaHei UI';}"
                        "QPushButton:hover {background:#e0e9ff;}")
        b.adjustSize()
        b.move(self.width()-b.width()-10, 39)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.test:
            self.test.move(self.width()-self.test.width()-10, 39)

    def contents(self, p):
        w = self.width()
        accent = "#344fae" if self.isChecked() else "#202f49"
        end = 66 if self.using else 44 if self.isChecked() else 18
        self.text_at(p, 15, 10, w-15-end, self.title, 14, accent, True)
        if self.using:
            self.text_at(p, w-62, 10, 48, "使用中", 12, "#14816b", True, True)
        elif self.isChecked():
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#516ccc"))
            p.drawEllipse(QRectF(w-33, 12, 18, 18))
            icon("check", "#ffffff", 13).paint(p, w-31, 14, 14, 14)
        x = 15
        for tag in self.tags:
            f = p.font()
            f.setPixelSize(12)
            f.setWeight(QFont.Normal)
            p.setFont(f)
            tw = p.fontMetrics().horizontalAdvance(tag)+14
            if x+tw > w-12-(self.test.width()+5 if self.test else 0):
                break
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#dce6ff" if self.isChecked() else "#eff3f9"))
            p.drawRoundedRect(QRectF(x, 41, tw, 21), 5, 5)
            self.text_at(p, x+7, 40, tw-12, tag, 12, "#50617e")
            x += tw+6


def _details(window, sub):
    reasons = sub.get("skipped", {})
    count = len(unique_nodes(sub["nodes"]))
    lines = [f'可选节点名称　{len(sub["nodes"])}', f"独立线路　{count}",
             f'其中同线路的其他名称　{len(sub["nodes"])-count}']
    if "skipped" in sub:
        lines.insert(0, f'订阅节点记录　{len(sub["nodes"])+sum(reasons.values())}')
    lines.extend(f"{reason}　{n}" for reason, n in reasons.items())
    QMessageBox.information(window, "导入详情", "\n".join(lines))


def subscription_board(window):
    subs = window.state["subscriptions"]
    account = window.selected()
    selection = account or window.state.get("pending_front", {})
    view = window.node_view
    sub = by_id(subs, view.get("sid")) or by_id(subs, selection.get("sub")) or subs[0]
    sid = sub["id"]
    if view.get("sid") != sid:
        view.clear()
        view["sid"] = sid
    # The picker shows original labels unless the user explicitly enabled masking.
    # This never changes the default IP mask on other pages.
    private = view.get("private", window.mask_subscription_names)
    editable = not (window.session.active or window.busy or window.route_token or
                    window.pending_account or window.mode in ("up", "testing", "stopping", "stop_failed"))

    def browse(new_id):
        if new_id != sid:
            window.node_view = {"sid": new_id, "private": private}
            window.draw()

    nodes = sub["nodes"]
    skipped = sum(sub.get("skipped", {}).values())
    merged = len(nodes) - len(unique_nodes(nodes))
    info = [f"{skipped} 条跳过"] if skipped else []
    if merged:
        info.append(f"{merged} 个别名")
    details = button(" · ".join(info) or "导入详情", "quiet", lambda: _details(window, sub),
                     "forward")
    details.setToolTip("查看导入统计和跳过原因")
    refresh = button("刷新", "quiet", lambda: window.import_task(sub["name"], sub["source"], sub["value"], sid), "refresh")
    remove = button("移除", "quiet", lambda: window.remove_sub(sub))
    refresh.setEnabled(editable)
    remove.setEnabled(editable)
    expiry = subscription_expiry_button(window, sub)
    if len(subs) == 1:
        # Avoid an almost empty row of cards for the frequent single-file setup.
        summary, lines = card(6)
        lines.setContentsMargins(16, 11, 16, 11)
        name = label(safe_alias(sub["name"], "订阅"), "section")
        name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        name.setToolTip("<qt>" + escape(name.text()) + "</qt>")
        title = row(icon_label("layers", "#5369b8", 19), name,
                    label(f"{len(nodes)} 个可选节点", "flag"), details, refresh, remove)
        title.setStretch(1, 1)
        lines.addLayout(title)
        stats = describe_subscription_stats(sub)
        source = "远程订阅" if private and sub.get("source") == "url" else stats.host
        texts = [source]
        if stats.usage != "未提供":
            texts.append(stats.usage)
        if stats.updated != "暂无记录":
            texts.append(stats.updated + " 更新")
        summary_text = label("    ·    ".join(texts), "sub")
        summary_text.setWordWrap(True)
        summary_text.setMinimumWidth(0)
        summary_text.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        line = row(summary_text, expiry)
        line.setStretch(0, 1)
        lines.addLayout(line)
        if stats.percent is not None:
            usage = QProgressBar()
            usage.setAccessibleName("订阅流量已用比例")
            usage.setFixedHeight(4)
            usage.setTextVisible(False)
            usage.setValue(stats.percent)
            usage.setStyleSheet("QProgressBar{border:0;border-radius:2px;background:#dfe6f7;}"
                                "QProgressBar::chunk{border-radius:2px;background:#5975d8;}")
            lines.addWidget(usage)
        window.layout.addWidget(summary)
    else:
        grid = CardGrid("subscriptionGrid", 257)
        grid.replace([SubscriptionTile(s, i, s["id"] == sid, private,
                                       lambda _, key=s["id"]: browse(key)) for i, s in enumerate(subs)])
        window.layout.addWidget(grid)
        window.layout.addLayout(row(expiry, details, None, refresh, remove))

    scope = selection_scope(window.state)
    bound = sid == selection.get("sub")
    pinned = selection.get("front", "") if bound else None
    active = selection.get("last") if bound and window.mode == "up" else None
    chain = not account or account.get("route") != "subscription"
    role = "前置" if chain else "出口"
    can_test = bool(account and bound and account.get("route") != "residential")
    options = [(i, fingerprint(n), n) for i, n in enumerate(nodes)]
    names, numbers, occurrences = [], {}, {}
    for _, fp, n in options:
        number = numbers.setdefault(fp, len(numbers)+1)
        occurrences[fp] = occurrences.get(fp, 0)+1
        masked = f"节点 {number:02d}"
        if occurrences[fp] > 1:
            masked += f" · 别名 {occurrences[fp]}"
        names.append(masked if private else node_label(n["name"], masked))

    def index_for(key):
        alias = selection.get("front_alias") if pinned else None
        first = None
        for i, fp, n in options:
            if fp == key:
                if alias == n["name"]:
                    return i
                if first is None:
                    first = i
        return first

    chosen = index_for(pinned)
    running = index_for(active)
    if not bound and account:
        status = "当前账号使用其他订阅" if account.get("sub") else "当前账号为家宽免前置"
    elif not bound and selection:
        status = "已预选其他订阅"
    elif pinned:
        status = ("已固定" if account else "已预选") + role + "  ·  " + (
            names[chosen] if chosen is not None else "节点已变更")
    else:
        status = "自动选择" + role
    if running is not None:
        status = "使用中  ·  " + names[running]
    if not editable and not window.busy:
        status += "    停止线路后可更换"
    panel, tools = card(9)
    tools.setContentsMargins(15, 12, 15, 13)
    heading = label("订阅节点", "section")
    current = label(status, "sub")
    current.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    current.setToolTip("<qt>" + escape(status) + "</qt>")
    if account:
        owner = label(account["name"][:14] + ("…" if len(account["name"]) > 14 else ""), "sub")
        owner.setToolTip("<qt>" + escape(account["name"]) + "</qt>")
        owner.setMaximumWidth(200)
        action = button("切换账号", "quiet", lambda: window.goto(7))
    else:
        owner = label("首个账号", "sub")
        action = button("添加账号", "quiet", window.account_form, "add")
    owner.setStyleSheet("background:#edf1fa;color:#465b8c;border-radius:7px;padding:3px 9px;")
    top = row(heading, 4, owner, current, action)
    top.setStretch(3, 1)
    tools.addLayout(top)
    search = search_box()
    search.setObjectName("nodeSearch")
    search.setMaxLength(90)
    search.setPlaceholderText("搜索节点编号" if private else "搜索节点名称或别名")
    search.setText(view.get("query", ""))
    protocols = Choice()
    protocols.setObjectName("nodeProtocol")
    protocols.setFixedWidth(124)
    protocols.addItem("全部协议", "")
    for typ in sorted(set(map(protocol, nodes))):
        protocols.addItem(typ, typ)
    protocols.setCurrentIndex(max(0, protocols.findData(view.get("type", ""))))

    def toggle():
        window.mask_subscription_names = not private or window.state.get("privacy", False)
        view.update(private=not private, query="", page=0)
        window.draw()

    eye = button("显示名称" if private else "隐藏名称", "secondary", toggle, "eye" if private else "eyeOff")
    eye.setObjectName("toggleNodeNames")
    eye.setToolTip("仅切换此页的节点名称和订阅域名显示")
    controls = row(search, protocols, eye)
    controls.setStretch(0, 1)
    if window.proxy_testing:
        controls.addWidget(button("取消测试", fn=window.cancel_proxy_test))
    tools.addLayout(controls)
    window.layout.addWidget(panel)
    tiles = CardGrid("nodeGrid", 232)
    window.layout.addWidget(tiles)
    empty = label("没有匹配的节点", "sub")
    empty.setAlignment(Qt.AlignCenter)
    window.layout.addWidget(empty)
    pager = QWidget()
    previous = button("上一页", fn=lambda: turn(-1))
    following = button("下一页", fn=lambda: turn(1))
    counter = label("", "sub")
    pager.setLayout(row(None, previous, counter, following, None))
    window.layout.addWidget(pager)

    def choose(index):
        if not editable or window.node_view is not view:
            return
        if index is None:
            if pinned != "":
                window.choose_node(scope, sid, "")
        elif index != chosen:
            _, fp, node = options[index]
            window.choose_node(scope, sid, fp, node["name"])

    def turn(change):
        view["page"] += change
        populate()
        window.scroll.ensureWidgetVisible(panel, 0, 15)

    def populate(*args):
        query = search.text().casefold().strip()
        typ = protocols.currentData()
        if args:
            view["page"] = 0
        view.update(query=search.text(), type=typ)
        matches = [(i, fp, n) for i, fp, n in options if (not typ or protocol(n) == typ)
                   and (not query or query in names[i].casefold())]
        pages = max(1, ceil(len(matches) / _PAGE))
        page = view["page"] = max(0, min(view.get("page", 0), pages-1))
        pager.setVisible(pages > 1)
        counter.setText(f"{page+1} / {pages}")
        previous.setEnabled(page > 0)
        following.setEnabled(page+1 < pages)
        heading.setText(f"订阅节点  {len(matches)}")
        items = []
        if not query and not typ and not page and (bound or not account):
            auto = NodeTile(-1, "自动选择", ["优先上次可用"], pinned == "" or not selection,
                            False, lambda: choose(None))
            auto.setEnabled(editable)
            items.append(auto)
        for i, fp, node in matches[page*_PAGE:(page+1)*_PAGE]:
            tags = [protocol(node)]
            if node.get("network") in ("ws", "grpc"):
                tags.append("WS" if node["network"] == "ws" else "gRPC")
            if node.get("reality-opts"):
                tags.append("REALITY")
            elif node.get("tls") and protocol(node) != "HTTPS":
                tags.append("TLS")
            tile = NodeTile(i, names[i], tags, i == chosen, i == running,
                            lambda _, index=i: choose(index))
            if can_test:
                key = (scope[0], fp)
                status_text, elapsed = getattr(window, "_proxy_times", {}).get(key, ("", None))
                if window.proxy_testing and window._proxy_job[0] == key:
                    status_text, elapsed = "验证中", None
                tile.add_test(lambda _, choice=fp: window._measure_proxy(account["id"], sid, choice),
                              status_text, elapsed, editable, chain)
            tile.setEnabled(editable)
            items.append(tile)
        tiles.replace(items)
        tiles.setVisible(bool(items))
        empty.setVisible(not items)

    search.textChanged.connect(populate)
    protocols.currentIndexChanged.connect(populate)
    populate()
