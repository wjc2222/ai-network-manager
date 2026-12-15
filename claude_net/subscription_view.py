"""The Clash page browses local imports. Only explicit clicks bind or test a route."""
from datetime import datetime
from html import escape
from math import ceil

from PySide6.QtCore import Qt, QRectF, QTimer
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (QAbstractButton, QGridLayout, QProgressBar, QSizePolicy,
                               QWidget)

from .catalog_rows import catalog_rows, import_details, unavailable_dialog
from .dialogs import safe_alias
from .model import by_id, fingerprint, node_label
from .node_delay import HOST, start_delay
from .proxy_pages import protocol, selection_scope
from .reminders import subscription_expiry_button
from .subscription_stats import describe_subscription_stats
from .theme import Choice, button, card, icon, icon_label, label, row, search_box

_PAGE = 120
_ACCENTS = (
    ("#4956cf", "#818dfb", "#e3e7ff", "layers"),
    ("#087d72", "#38c6ab", "#d8f4ee", "globe"),
    ("#7845bd", "#b58af1", "#efe5ff", "home"),
    ("#b5571b", "#ffa95b", "#ffecd9", "bolt"),
)
_DELAY_HINT = (f"通过节点访问 https://{HOST}/generate_204，计入隧道和 TLS 握手。"
               "单独测试节点，不经过家宽，不切换线路。结果仅保留在本次运行中。")


def _node_action_style(color, size=13, padding=8):
    return (f"QPushButton {{font-size:{size}px;color:{color};min-height:26px;padding:0 {padding}px;"
            "background:#ffffff;border:1px solid #ccd4e8;border-radius:8px;}"
            "QPushButton:hover {background:#eef0ff;border-color:#929ce0;}"
            "QPushButton:focus {background:#eef0ff;border-color:#4956cf;}"
            "QPushButton:pressed {background:#dce1ff;border-color:#3644b4;}"
            "QPushButton:disabled {background:#f5f7fc;border-color:#dce1ee;color:#818ca3;}")


def _delay_summary(keys, values):
    measured = [values[key] for key in keys if key in values]
    if not measured:
        return "延时未测"
    passed = [ms for ms in measured if ms is not None]
    result = f"最快 {min(passed)} ms" if passed else "测量失败"
    return f"{result}  ·  已测 {len(measured)}/{len(keys)}"


def favorites(state):
    return set(state.get("favorite_nodes", []))


def change_favorite(state, sid, fp):
    sub = by_id(state["subscriptions"], sid)
    if not sub or not any(fingerprint(node) == fp for node in sub["nodes"]):
        raise ValueError("节点已变更，请重新选择。")
    saved = favorites(state)
    saved.symmetric_difference_update({fp})
    state["favorite_nodes"] = sorted(saved)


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
        if not self.isEnabled():
            bg, edge = "#f5f7fc", "#afb9dd" if selected else "#dfe4ef"
        elif self.isDown():
            bg, edge = "#dfe4ff", "#3644b4"
        elif selected:
            bg, edge = "#e7ebff" if hover else "#f0f2ff", "#626fdd"
        else:
            bg, edge = ("#fafaff", "#9aa5e0") if hover else ("#ffffff", "#dbe1ef")
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setBrush(QColor(bg))
            p.setPen(QPen(QColor("#3644b4" if self.hasFocus() else edge), 2 if self.hasFocus() else 1))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 14, 14)
            if not self.isEnabled():
                p.setOpacity(.68)
            self.contents(p)

    @staticmethod
    def selection_mark(p, x, y):
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#4956cf"))
        p.drawEllipse(QRectF(x, y, 18, 18))
        icon("check", "#ffffff", 14).paint(p, x+2, y+2, 14, 14)


class SubscriptionTile(Tile):
    def __init__(self, sub, index, chosen, private, activate):
        name = safe_alias(sub["name"], "订阅")
        super().__init__(f"subscriptionCard_{index}", f"{index+1:02d}  {name}",
                         chosen, 162, activate)
        self.name = name
        self.number = f"{index+1:02d}"
        self.accent = _ACCENTS[index % len(_ACCENTS)]
        self.stats = describe_subscription_stats(sub)
        self.source = "远程订阅" if private and sub.get("source") == "url" else self.stats.host
        self.count = f'{len(catalog_rows(sub))} 个节点'
        expiry = sub.get("expiry")
        self.due = "到期日期未提供"
        if expiry:
            stamp = datetime.fromtimestamp(expiry).strftime("%Y-%m-%d %H:%M") if type(expiry) is int else expiry
            self.due = f"{stamp} 到期"
        self.usage = self.stats.usage if self.stats.usage != "未提供" else "暂无流量数据"
        self.set_delay("延时未测")

    def set_delay(self, text):
        self.delay = text
        lines = [self.title, self.source, self.count, self.usage, self.due, self.delay,
                 "更新于 " + self.stats.updated if self.stats.updated != "暂无记录" else ""]
        self.setToolTip("<qt>" + "<br>".join(escape(x) for x in lines if x) + "</qt>")
        self.setAccessibleDescription("，".join(x for x in lines[1:] if x))
        self.update()

    def contents(self, p):
        w = self.width()-32
        ink, light, track, symbol = self.accent
        gradient = QLinearGradient(16, 14, 51, 49)
        gradient.setColorAt(0, QColor(light))
        gradient.setColorAt(1, QColor(ink))
        p.setPen(Qt.NoPen)
        p.setBrush(gradient)
        p.drawRoundedRect(QRectF(16, 15, 36, 36), 11, 11)
        icon(symbol, "#ffffff", 22).paint(p, 23, 22, 22, 22)
        n = self.text_at(p, 16, 10, w, self.number, 14, ink, True, True)
        if self.isChecked():
            self.selection_mark(p, 16+w-n-24, 12)
            n += 24
        self.text_at(p, 62, 10, w-52-n, self.name, 16, "#1c2540", True)
        measured = "已测" in self.delay
        count_y = 31 if measured else 128
        n = self.text_at(p, 16, count_y, w, self.count, 13, ink, True, True)
        self.text_at(p, 62, 31, w-46-(n+5 if measured else 0), self.source, 13)
        icon("clock", "#677591", 15).paint(p, 16, 65, 15, 15)
        self.text_at(p, 37, 61, w-21, self.due, 14, "#34415d", True)
        percent = self.stats.percent
        available = w
        if percent is not None:
            available -= self.text_at(p, 16, 88, w, f"{percent}%", 14, ink, True, True)+7
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(track))
            p.drawRoundedRect(QRectF(16, 115, w, 6), 3, 3)
            if percent:
                end = w*percent/100
                bar = QLinearGradient(16, 0, 16+end, 0)
                bar.setColorAt(0, QColor(ink if percent < 90 else "#c8592b"))
                bar.setColorAt(1, QColor(light if percent < 90 else "#ffa766"))
                p.setBrush(bar)
                p.drawRoundedRect(QRectF(16, 115, end, 6), 3, 3)
        self.text_at(p, 16, 88, available, self.usage, 14, "#34415d", True)
        tone = "#087d72" if " ms" in self.delay else "#b44b38" if "失败" in self.delay else "#606e88"
        icon("pulse", tone, 16).paint(p, 16, 131, 16, 16)
        self.text_at(p, 37, 128, w-21-(0 if measured else n+5), self.delay, 13, tone)


class NodeTile(Tile):
    def __init__(self, index, title, tags, chosen, using, activate):
        super().__init__("nodeAuto" if index < 0 else f"nodeCard_{index}", title, chosen, 90, activate)
        self.automatic = index < 0
        self.tags = tags
        self.using = using
        self.test = self.star = self.delay = None
        state = "使用中" if using else "已选择" if chosen else ""
        self.setAccessibleDescription("，".join([*tags, state]))
        self.setToolTip("<qt>" + escape(title) + "</qt>")

    def add_favorite(self, action, saved):
        b = self.star = button("★" if saved else "☆", "quiet", action)
        b.setObjectName(self.objectName() + "_favorite")
        b.setAccessibleName(("取消收藏 " if saved else "收藏 ") + self.title)
        b.setToolTip("取消收藏此线路" if saved else "收藏此线路及其别名")
        b.setParent(self)
        color = "#a86908" if saved else "#677794"
        b.setStyleSheet(_node_action_style(color, size=17, padding=0))
        b.setFixedSize(29, 28)

    def add_test(self, action, status, ms, enabled, chain):
        value = f"{ms} ms" if ms else {"验证失败": "失败", "出口未核实": "未通过",
                                       "验证中": "验证中"}.get(status, "")
        tint = ("#15836a" if ms < 800 else "#4169c7" if ms < 2000 else "#b36a22") if ms else (
            "#aa5147" if value in {"失败", "未通过"} else "#5169ac")
        b = self.test = button(("双点 " + value).strip(), "quiet", action)
        b.setParent(self)
        b.setEnabled(enabled)
        b.setObjectName(self.objectName() + "_test")
        b.setAccessibleName(("双点核验整条线路 " if chain else "双点核验出口 ") + self.title)
        b.setToolTip(("经此前置连接家宽" if chain else "经此节点访问公网") +
                     "，显示两个 HTTPS 出口探测点的合计耗时。测试不会更改选择。")
        b.setStyleSheet(_node_action_style(tint))
        b.adjustSize()
        self.place_actions()

    def add_delay(self, key, action):
        self.delay_key = key
        b = self.delay = button("测延时", "quiet", action)
        b.setParent(self)
        b.setObjectName(self.objectName() + "_delay")
        b.setToolTip(_DELAY_HINT)

    def show_delay(self, text):
        b = self.delay
        b.setText(text)
        b.setAccessibleName(f"{self.title}，节点延时，{text}")
        tint = "#14816b" if " ms" in text else "#aa5147" if text == "失败" else "#435dc0"
        b.setStyleSheet(_node_action_style(tint))
        b.adjustSize()
        self.place_actions()
        self.update()

    def place_actions(self):
        x = self.width()-13
        for b in (self.delay, self.test):
            if b:
                x -= b.width()
                b.move(x, 63-b.height()//2)
                x -= 6

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.place_actions()
        if self.star:
            self.star.move(self.width()-42, 11)

    def contents(self, p):
        right = self.width() - (50 if self.star else 15)
        accent = "#3846bd" if self.isChecked() else "#1c2540"
        x = 16
        if self.automatic:
            icon("route", "#4956cf", 18).paint(p, x, 16, 18, 18)
            x += 25
        if self.using:
            self.text_at(p, right-48, 14, 48, "使用中", 13, "#087d72", True, True)
            right -= 54
        elif self.isChecked():
            self.selection_mark(p, right-18, 16)
            right -= 25
        title_start, title_end = x, right
        right = self.width()-13-sum(b.width()+6 for b in (self.test, self.delay) if b)
        x = 16
        if not self.star and not self.automatic:
            self.text_at(p, right-60, 52, 60, "不可用", 13, "#a4531a", True, True)
            right -= 66
        for i, tag in enumerate(self.tags):
            f = p.font()
            f.setPixelSize(13)
            f.setWeight(QFont.DemiBold)
            p.setFont(f)
            tw = p.fontMetrics().horizontalAdvance(tag)+14
            y = 51
            if x+tw > right:
                if i or tw > title_end-title_start-54:
                    break
                # Two timing results may occupy the lower row at minimum width.
                x, y = title_end-tw, 13
                title_end = x-6
            if self.automatic:
                ink, fill = "#4956cf", "#e8ebff"
            elif not self.star:
                ink, fill = "#a4531a", "#ffefdc"
            elif i or tag in ("VMess", "VLESS", "Trojan"):
                ink, fill = "#7445ac", "#f1eaff"
            else:
                ink, fill = "#127568", "#e0f6f1"
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(fill))
            p.drawRoundedRect(QRectF(x, y, tw, 24), 7, 7)
            self.text_at(p, x+7, y+1, tw-12, tag, 13, ink, True)
            x += tw+6
        self.text_at(p, title_start, 14, title_end-title_start, self.title, 16, accent, True)


def _protocol(node):
    return node["type"] if "unavailable" in node else protocol(node)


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
    discreet = getattr(window, "discreet", False)
    private = discreet or view.get("private", window.mask_subscription_names)
    editable = window._can_edit_route()

    def browse(new_id):
        if new_id != sid:
            window.node_view = {"sid": new_id, "private": private}
            window.draw()

    nodes = catalog_rows(sub)
    delay_keys = [{(s["id"], fingerprint(n)) for n in s["nodes"]} for s in subs]
    details = button("订阅详情", "quiet", lambda: import_details(window, sub), "forward")
    details.setObjectName("subscriptionDetails")
    details.setToolTip("查看订阅条目和导入统计")
    refresh = button("刷新", "quiet", lambda: window.refresh_subscription(sub), "refresh")
    remove = button("移除", "quiet", lambda: window.remove_sub(sub))
    refresh.setEnabled(editable)
    remove.setEnabled(editable)
    expiry = subscription_expiry_button(window, sub)
    if len(subs) == 1:
        # Avoid an almost empty row of cards for the frequent single-file setup.
        summary, lines = card(6)
        lines.setContentsMargins(16, 11, 16, 11)
        name = label("订阅 01" if discreet else safe_alias(sub["name"], "订阅"), "section")
        name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        name.setToolTip("<qt>" + escape(name.text()) + "</qt>")
        title = row(icon_label("layers", "#4956cf", 23), name,
                    label(f"{len(nodes)} 个节点", "flag"), details, refresh, remove)
        title.setStretch(1, 1)
        lines.addLayout(title)
        stats = describe_subscription_stats(sub)
        source = "远程订阅" if private and sub.get("source") == "url" else stats.host
        texts = [source, stats.usage if stats.usage != "未提供" else "暂无流量数据"]
        if stats.updated != "暂无记录":
            texts.append(stats.updated + " 更新")
        summary_text = label("    ·    ".join(texts), "sub")
        summary_text.setWordWrap(True)
        summary_text.setMinimumWidth(0)
        summary_text.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        line = row(summary_text, expiry)
        line.setStretch(0, 1)
        lines.addLayout(line)
        single_delay = label("", "sub")
        single_delay.setObjectName("subscriptionDelay")
        lines.addWidget(single_delay)
        if stats.percent is not None:
            usage = QProgressBar()
            usage.setAccessibleName("订阅流量已用比例")
            usage.setFixedHeight(6)
            usage.setTextVisible(False)
            usage.setValue(stats.percent)
            start, end = ("#4956cf", "#818dfb") if stats.percent < 90 else ("#c8592b", "#ffa766")
            usage.setStyleSheet("QProgressBar{border:0;border-radius:3px;background:#e3e7ff;}"
                                "QProgressBar::chunk{border-radius:3px;background:"
                                f"qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 {start},stop:1 {end});}}")
            lines.addWidget(usage)
        window.layout.addWidget(summary)
    else:
        grid = CardGrid("subscriptionGrid", 211)
        grid.replace([SubscriptionTile(dict(s, name="订阅") if discreet else s, i, s["id"] == sid, private,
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
    saved = favorites(window.state)
    filtered = set()
    options = [(i, None if "unavailable" in n else fingerprint(n), n) for i, n in enumerate(nodes)]
    names = []
    for i, _, n in options:
        masked = f"节点 {i+1:02d}"
        names.append(masked if private else node_label(n["name"], masked))

    def index_for(key):
        if not key:
            return None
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
        account_name = "当前账号" if discreet else account["name"]
        owner = label(account_name[:14] + ("…" if len(account_name) > 14 else ""), "sub")
        owner.setToolTip("<qt>" + escape(account_name) + "</qt>")
        owner.setMaximumWidth(200)
        action = button("批量双点核验", "secondary", lambda: window.measure_batch(scope, sid, filtered), "pulse")
        action.setObjectName("batchMeasure")
        action.setToolTip("按当前账号线路逐条核验筛选结果，显示两个 HTTPS 出口探测点的合计耗时。"
                          if can_test else "仅可核验当前账号绑定的订阅")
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
    for typ in sorted(set(map(_protocol, nodes))):
        protocols.addItem(typ, typ)
    protocols.setCurrentIndex(max(0, protocols.findData(view.get("type", ""))))

    def toggle():
        window.mask_subscription_names = not private or window.state.get("hide_nodes", window.state.get("privacy", False))
        view.update(private=not private, query="", page=0)
        window.draw()

    eye = button("显示名称" if private else "隐藏名称", "secondary", toggle, "eye" if private else "eyeOff")
    eye.setEnabled(not discreet)
    eye.setObjectName("toggleNodeNames")
    eye.setToolTip("仅切换此页的节点名称和订阅域名显示")
    only = button("只看收藏", fn=lambda: populate(True))
    only.setObjectName("favoriteFilter")
    only.setCheckable(True)
    only.setChecked(view.get("favorites", False))
    only.setStyleSheet("QPushButton:checked {background:#e8edff;color:#3852bf;border-color:#97a7e8;}")
    controls = row(search, protocols, only, eye)
    controls.setStretch(0, 1)
    progress = window._proxy_job[0] if window.proxy_testing else None
    live = progress if isinstance(progress, dict) and "delays" in progress else {}
    delay_note = label("节点延时  ·  HTTPS 204" if editable or window.busy else "停止线路后可测延时", "sub")
    delay_note.setToolTip(_DELAY_HINT)
    delay_note.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    if progress is not None:
        cancel = button("停止测速" if live else "取消测试", fn=window.cancel_proxy_test)
        cancel.setObjectName("cancelMeasure")
        actions = row(delay_note, cancel)
    else:
        measure = button("测本订阅延时", "secondary", lambda: start_delay(window, sid), "pulse")
        measure.setObjectName("measureSubscription")
        measure.setEnabled(editable and bool(sub["nodes"]))
        measure.setToolTip("测本订阅全部独立节点，不受当前筛选限制。" + _DELAY_HINT)
        measure_all = button("测全部订阅", "secondary", lambda: start_delay(window), "layers")
        measure_all.setObjectName("measureAllSubscriptions")
        measure_all.setEnabled(editable and any(delay_keys))
        measure_all.setToolTip("逐份测试本机全部已导入订阅，同一订阅内的别名共享结果。" + _DELAY_HINT)
        actions = row(delay_note, measure, measure_all)
    actions.setStretch(0, 1)
    tools.addLayout(actions)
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
        if window.node_view is not view:
            return
        if index is not None and options[index][1] is None:
            unavailable_dialog(window, options[index][2])
            return
        if not editable or not window._can_edit_route():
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

    def star(fp):
        if window.node_view is not view or not window._can_edit_route():
            return
        if window.save(lambda state: change_favorite(state, sid, fp)):
            window.draw()

    def update_delays():
        values = getattr(window, "_node_delays", {})
        if live:
            values = {k: v for k, v in values.items() if k not in live["targets"]}
            values.update(live["delays"].copy())
        if len(subs) == 1:
            single_delay.setText(_delay_summary(delay_keys[0], values))
        else:
            for tile, keys in zip(grid.items, delay_keys):
                tile.set_delay(_delay_summary(keys, values))
        for tile in tiles.items:
            if tile.delay:
                key = tile.delay_key
                if key == live.get("current"):
                    text = "测速中"
                elif key in values:
                    text = f"{values[key]} ms" if values[key] else "失败"
                else:
                    text = "等待中" if key in live.get("targets", ()) else "测延时"
                if text != tile.delay.text() or not tile.delay.accessibleName():
                    tile.show_delay(text)

    def populate(*args):
        query = search.text().casefold().strip()
        typ = protocols.currentData()
        if args:
            view["page"] = 0
        view.update(query=search.text(), type=typ, favorites=only.isChecked())
        matches = [(i, fp, n) for i, fp, n in options if (not typ or _protocol(n) == typ)
                   and (not only.isChecked() or fp in saved)
                   and (not query or query in names[i].casefold())]
        filtered.clear()
        filtered.update(fp for i, fp, n in matches if fp is not None)
        if account:
            action.setEnabled(editable and can_test and bool(filtered))
        pages = max(1, ceil(len(matches) / _PAGE))
        page = view["page"] = max(0, min(view.get("page", 0), pages-1))
        pager.setVisible(pages > 1)
        counter.setText(f"{page+1} / {pages}")
        previous.setEnabled(page > 0)
        following.setEnabled(page+1 < pages)
        heading.setText(f"订阅节点  {len(matches)}")
        items = []
        if sub["nodes"] and not query and not typ and not page and not only.isChecked() and (bound or not account):
            auto = NodeTile(-1, "自动选择", ["优先上次可用"], pinned == "" or not selection,
                            False, lambda: choose(None))
            auto.setEnabled(editable)
            items.append(auto)
        for i, fp, node in matches[page*_PAGE:(page+1)*_PAGE]:
            tags = [_protocol(node)]
            if node.get("network") in ("ws", "grpc"):
                tags.append("WS" if node["network"] == "ws" else "gRPC")
            if node.get("reality-opts"):
                tags.append("REALITY")
            elif node.get("tls") and protocol(node) != "HTTPS":
                tags.append("TLS")
            tile = NodeTile(i, names[i], tags, i == chosen, i == running,
                            lambda _, index=i: choose(index))
            tile.setEnabled(editable or fp is None)
            items.append(tile)
            if fp is None:
                continue
            tile.add_favorite(lambda _, choice=fp: star(choice), fp in saved)
            tile.add_delay((sid, fp), lambda _, choice=fp: start_delay(window, sid, choice))
            if can_test:
                key = (scope[0], fp)
                status_text, elapsed = getattr(window, "_proxy_times", {}).get(key, ("", None))
                if window.proxy_testing and window._proxy_job[0] == key:
                    status_text, elapsed = "验证中", None
                tile.add_test(lambda _, choice=fp: window._measure_proxy(account["id"], sid, choice),
                              status_text, elapsed, editable, chain)
        tiles.replace(items)
        update_delays()
        tiles.setVisible(bool(items))
        empty.setVisible(not items)

    search.textChanged.connect(populate)
    protocols.currentIndexChanged.connect(populate)
    populate()
    if isinstance(progress, dict):
        stop = window._proxy_job[1]
        timer = QTimer(cancel)

        def report():
            title = "正在停止" if stop.is_set() else "节点延时" if live else "双点核验"
            delay_note.setText(f'{title}  ·  {progress["count"]}/{progress["total"]}')
            cancel.setEnabled(not stop.is_set())
            if live:
                update_delays()

        timer.timeout.connect(report)
        report()
        timer.start(250)
