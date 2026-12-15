"""Native account cards with per-account route and service records."""
from datetime import datetime
from html import escape

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter
from PySide6.QtWidgets import (
    QBoxLayout, QDialog, QFrame, QHBoxLayout, QLabel, QMenu,
    QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from .account_extras import account_avatar, account_note, edit_extras
from .account_labels import TagChips, edit_tags
from .dialog_shell import DialogShell
from .route_trends import MiniTrend, TrendPanel, summary
from .reminders import DEFAULT_DAYS, describe_expiry
from .dialogs import safe_alias
from .entitlements import PRODUCTS, display_time, product_for
from .exit_details import ExitDetails, card_summary, configure_probe_button
from .model import ROUTE_LABELS, by_id
from .proxy_pages import protocol
from .targets import TARGETS
from .theme import Choice, from_svg, icon, icon_label, button, row, label


_BRANDS = {
    "claude": ("app", "#af4b2b", "#ffe6d6", "#f1c5ac"),
    "gemini": ("spark", "#5946b9", "#eae5ff", "#cec3fa"),
    "gpt": ("chat", "#087265", "#d6f5ed", "#a9e2d6"),
    "antigravity": ("gravity", "#235fa2", "#dfedff", "#b6d7f8"),
}

_EXTRA = {
    "next": '<path d="M9 5.5 14.6 11a1.4 1.4 0 0 1 0 2L9 18.5" stroke-width="2.2"/>',
    "calendar": '<rect x="3.7" y="5" width="16.6" height="15.5" rx="3"/><path d="M7.8 3v4m8.4-4v4M4 10h16m-12 4h3"/>',
}

_STYLE = """
QFrame#accountTile {border:1px solid #dce2f0;border-radius:18px;}
QFrame#accountTile[currentAccount="true"] {border-color:#949fee;}
QFrame#accountTile QLabel {background:transparent;border:none;color:#49566c;font-size:14px;}
QFrame#accountTile QLabel#cardName {color:#192238;font-size:18px;font-weight:650;}
QComboBox#cardProduct {min-height:18px;padding:0 2px 0 10px;border:1px solid #e1e5ed;
    border-radius:10px;background:rgba(255,255,255,210);font-size:14px;font-weight:600;}
QComboBox#cardProduct:hover,QComboBox#cardProduct:focus {border-color:#8395da;background:#f3f6ff;}
QComboBox#cardProduct::drop-down {width:22px;}
QFrame#accountTile QLabel#routeDetail,QFrame#accountTile QLabel#defaultClient {color:#5e6a83;font-size:14px;}
QFrame#accountTile QLabel#cardRoute {font-size:15px;font-weight:600;color:#27354f;}
QFrame#networkFields {background:transparent;border:0;}
QFrame#accountTile QLabel#sharedExit {color:#90520c;background:#fff3df;border-radius:7px;
    font-size:12px;padding:2px 7px;}
QFrame#accountTile QLabel#accountPin {color:#42516b;font-size:14px;font-weight:500;}
QFrame#accountTile QPushButton#cardTrend {border:1px solid #dae2f2;background:#f8faff;padding:0;min-height:30px;border-radius:9px;}
QFrame#accountTile QPushButton#cardTrend:hover {background:#e9effd;border-color:#adbeea;}
QFrame#accountTile QPushButton#cardTrend:focus {border-color:#526bc5;}
QFrame#accountTile QPushButton#cardTrend:pressed {background:#dce5ff;}
QFrame#accountTile QLabel#tileLatency {font-size:14px;color:#43558e;font-weight:550;}
QFrame#accountTile QLabel#tilePassed {color:#5b6881;font-size:13px;font-weight:500;}
QFrame#accountTile QLabel#sectionHeading,QFrame#accountTile QLabel#memberHeading {
    color:#4e5e79;font-weight:500;font-size:14px;}
QFrame#accountTile QLabel#cardResetTime,QFrame#accountTile QLabel#cardExpiryTime {
    color:#64718a;font-size:13px;}
QFrame#accountTile QLabel#cardResetRemaining,QFrame#accountTile QLabel#cardExpiryRemaining {
    color:#202e44;font-size:16px;font-weight:600;}
QFrame#accountTile QLabel#cardResetRemaining[recorded="false"],
QFrame#accountTile QLabel#cardExpiryRemaining[recorded="false"] {color:#6a7790;font-size:14px;font-weight:400;}
QFrame#accountTile QPushButton[timeField="true"] {background:#fcfdff;border:1px solid #dce3ee;
    min-height:84px; padding:0; border-radius:12px;}
QFrame#accountTile QPushButton[recorded="true"] {background:#f4f5ff;border-color:#dadeff;}
QFrame#accountTile QPushButton[expiryState="normal"][recorded="true"] {background:#edf9f6;border-color:#c9e9e2;}
QFrame#accountTile QPushButton[expiryState="soon"] {background:#fff6e9;border-color:#f4d9af;}
QFrame#accountTile QPushButton[expiryState="past"] {background:#fff3f2;border-color:#f4cfcc;}
QFrame#accountTile QPushButton[timeField="true"]:hover {background:#eef1ff;border-color:#adbeea;}
QFrame#accountTile QPushButton[timeField="true"]:focus {border-color:#526bc5;}
QFrame#accountTile QPushButton[timeField="true"]:pressed {background:#dfe5fc;}
QFrame#accountTile QPushButton#resetStrip QLabel#cardResetRemaining[recorded="true"] {color:#424eb3;}
QFrame#accountTile QPushButton#memberStrip[expiryState="normal"] QLabel#cardExpiryRemaining[recorded="true"] {color:#126957;}
QFrame#accountTile QPushButton#memberStrip[expiryState="soon"] QLabel#cardExpiryRemaining {color:#a6550b;}
QFrame#accountTile QPushButton#memberStrip[expiryState="past"] QLabel#cardExpiryRemaining {color:#b33c32;}
QFrame#accountTile QLabel#cardStatus {color:white;background:#4956cf;font-size:12px;
    font-weight:600;border-radius:9px;padding:1px 8px;}
QFrame#accountTile QLabel#networkStatus {color:#63718a;font-size:13px;}
QFrame#accountTile QPushButton#cardExitDetails {padding:0;min-height:26px;border:1px solid #d7dfee;
    border-radius:9px;background:#fff;}
QFrame#accountTile QPushButton#cardExitDetails:hover {background:#eef3fc;border-color:#adbeea;}
QFrame#accountTile QPushButton#cardExitDetails:focus {border-color:#526bc5;}
QFrame#accountTile QPushButton#cardExitDetails:pressed {background:#e0e7f9;}
QFrame#accountTile QPushButton#cardCheckExit {padding:0 7px;min-height:34px;border-radius:8px;
    background:#fff;border:1px solid #dce2eb;color:#384962;font-size:14px;}
QFrame#accountTile QPushButton#cardCheckExit:enabled:hover {background:#e6edff;border-color:#b6c5ee;}
QFrame#accountTile QPushButton#cardCheckExit:enabled:focus {border-color:#7288ca;}
QFrame#accountTile QPushButton#cardCheckExit:enabled:pressed {background:#d9e3fd;}
QFrame#accountTile QPushButton#cardCheckExit:disabled {background:#f4f5f8;border-color:#e8ebf2;color:#798498;}
QFrame#accountTile QPushButton#cardPrimary,QPushButton#cardConfigure,QPushButton#cardMore {
    min-height:34px;border-radius:8px;background:#fff;border:1px solid #cdd8eb;
    color:#48566c;padding:0 6px;font-size:14px;}
QFrame#accountTile QPushButton#cardPrimary {background:#eef1ff;color:#4055c7;border-color:#c1cff4;font-weight:600;padding:0 10px;}
QFrame#accountTile[currentAccount="true"] QPushButton#cardPrimary {
    background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #5967df,stop:1 #454fc5);
    border-color:#3d49bc;color:#ffffff;}
QFrame#accountTile[currentAccount="true"] QPushButton#cardPrimary:hover {background:#374fc8;color:#ffffff;}
QFrame#accountTile[currentAccount="true"] QPushButton#cardPrimary:disabled {background:#eceff3;color:#8793a5;border-color:#dce1e7;}
QFrame#accountTile QPushButton#cardPrimary:hover,QPushButton#cardConfigure:hover,QPushButton#cardMore:hover {
    background:#e1e7f7;border-color:#c5d0e9;}
QFrame#accountTile QPushButton[timeField="true"]:disabled,
QFrame#accountTile QPushButton#cardExitDetails:disabled,QFrame#accountTile QPushButton#cardTrend:disabled,
QFrame#accountTile QPushButton#cardPrimary:disabled,QPushButton#cardConfigure:disabled,QPushButton#cardMore:disabled {
    background:#f2f4f8;color:#818da3;border-color:#dce2ed;}
QFrame#accountTile QPushButton:focus {border-color:#8898cd;}
QFrame#accountTile QPushButton#cardPrimary:enabled:focus,
QFrame#accountTile QPushButton#cardConfigure:enabled:focus,
QFrame#accountTile QPushButton#cardMore:enabled:focus {border-color:#526bc5;}
QFrame#accountTile[currentAccount="true"] QPushButton#cardPrimary:enabled:focus {border-color:#182e85;}
QFrame#accountTile QPushButton#cardPrimary:enabled:pressed,
QFrame#accountTile QPushButton#cardConfigure:enabled:pressed,
QFrame#accountTile QPushButton#cardMore:enabled:pressed {background:#d5dff4;border-color:#a0b0d7;}
QFrame#accountTile[currentAccount="true"] QPushButton#cardPrimary:enabled:pressed {background:#32467f;color:white;}
QPushButton#cardMore {padding:0;}
QPushButton#cardMore::menu-indicator {image:none;width:0;}
"""


def _label(text, name):
    w = QLabel()
    w.setObjectName(name)
    w.setTextFormat(Qt.PlainText)
    w.setText(text)
    return w


def _symbol(glyph, color, size):
    if glyph in _EXTRA:
        return from_svg(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
            f'stroke="{color}" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round">'
            f'{_EXTRA[glyph]}</svg>', size)
    return icon(glyph, color, size)


def _glyph(glyph, color, size):
    w = icon_label(_symbol(glyph, color, size), size=size)
    w.setObjectName("tileIcon")
    return w


def _action(text, name, glyph, fn=None, *, ink="#556786"):
    w = QPushButton(text)
    w.setObjectName(name)
    w.setCursor(Qt.PointingHandCursor)
    w.setIcon(_symbol(glyph, ink, 16))
    w.setIconSize(QSize(15, 15))
    if fn:
        w.clicked.connect(fn)
    return w


def _restyle(widget):
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


class _ElidedLabel(QLabel):
    def __init__(self, name, field):
        super().__init__()
        self.full_name = name
        self.setTextFormat(Qt.PlainText)
        self.setObjectName(field)
        self.setAccessibleName(name)
        self.setText(name)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)

    def minimumSizeHint(self):
        return QSize(0, super().minimumSizeHint().height())

    def sizeHint(self):
        # Anchor the current badge next to the full name even after a narrow-window elision.
        return QSize(self.fontMetrics().horizontalAdvance(self.full_name) + 2, super().sizeHint().height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        text = self.fontMetrics().elidedText(self.full_name, Qt.ElideRight, self.contentsRect().width())
        self.setText(text)
        self.setToolTip("<qt>" + escape(self.full_name) + "</qt>" if text != self.full_name else "")


class ResetWeek(QWidget):
    """Highlight the weekday of the recorded reset in local time."""
    def __init__(self):
        super().__init__()
        self.setObjectName("resetWeek")
        self.setFixedSize(53, 9)
        self.day = None

    def set_day(self, day):
        if self.day != day:
            self.day = day
            desc = f"重置日 {day.isoformat()}，星期{'一二三四五六日'[day.weekday()]}" if day else ""
            self.setAccessibleName(desc)
            self.setToolTip(desc)
            self.update()
        self.setVisible(day is not None)

    def paintEvent(self, event):
        if self.day is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        width = self.width() / 7
        for n in range(7):
            selected = n == self.day.weekday()
            left = n * width + 1
            span = width - 2
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#5369c2" if selected else "#dce2ef"))
            painter.drawRoundedRect(QRectF(left, 2, span, 5), 2, 2)
        painter.end()


class TrendDialog(QDialog):
    def __init__(self, window, account):
        super().__init__(window)
        self.window_manager, self.owner = window, account["id"]
        shell = DialogShell(self, "线路趋势", "chart", width=690)
        shell.add_owner(window.display_owner(account["id"], account["name"]) if getattr(window, "discreet", False) else account["name"])
        shell.fields.setContentsMargins(18, 16, 18, 14)
        self.overall = label("", "sub")
        self.overall.setObjectName("trendSummary")
        self.overall.setWordWrap(True)
        self.panel = TrendPanel(account)
        self.panel.name.hide()
        self.panel.chart.setFixedHeight(159)
        self.panel.setStyleSheet("QFrame#card {background:transparent;border:0;}")
        self.panel.layout().setContentsMargins(0, 0, 0, 0)
        self.panel.layout().setSpacing(15)
        shell.fields.addWidget(self.panel)
        shell.fields.addWidget(self.overall)
        self.refresh()
        close = button("完成", "primary", self.accept)
        close.setAutoDefault(False)
        shell.outer.addLayout(row(label("按采样顺序排列，左右键查看每次结果", "muted"), None, close))
        window.events.exit_changed.connect(self.refresh)

    def refresh(self):
        account = by_id(self.window_manager.state["accounts"], self.owner)
        if account:
            self.panel.set_account(account)
            data = self.panel.chart.samples
            passed = self.panel.chart.stats["passed"]
            lost = sum(s["result"] == "lost" for s in data)
            errors = len(data) - passed - lost
            duration = [s["latency_ms"] for s in data if s["latency_ms"] is not None]
            text = f"通过 {passed} 次　　核验失败或不符 {errors} 次　　线路中断 {lost} 次"
            if duration:
                text += f"　　平均响应 {round(sum(duration)/len(duration))} ms"
            self.overall.setText(text if data else "从当前账号卡片点击「核验出口」开始记录。")
        else:
            self.reject()


class AccountTile(QFrame):
    CARD_HEIGHT = 380
    WIDE_HEIGHT = 286

    def __init__(self, window, account, product=None, on_product=None, *, index=1, shared=0):
        super().__init__(window)
        self.manager, self.account = window, account
        self.owner = account["id"]
        self.discreet = getattr(window, "discreet", False)
        self.display_name = f"账号 {index:02}" if self.discreet else account["name"]
        self.note = "" if self.discreet else account_note(account)
        self.shared = shared
        self.on_product = on_product
        self.current = self.owner == window.state["selected"]
        target = account.get("target", window.state.get("target", "desktop"))
        self.target = TARGETS[target]
        self.product = product if product in PRODUCTS else product_for(target)
        self.setObjectName("accountTile")
        self.setProperty("accountId", self.owner)
        self.setProperty("currentAccount", self.current)
        self.setAccessibleName(self.display_name)
        self.setMinimumWidth(332)
        self.setMaximumWidth(1124)
        self.setMinimumHeight(self.CARD_HEIGHT)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        # The wash identifies the account's launch app even when viewing another service's dates.
        tint = _BRANDS[product_for(target)][2]
        self.setStyleSheet(_STYLE + f"""
            QFrame#accountTile {{background:qradialgradient(cx:0.02,cy:0,radius:0.53,
                fx:0.02,fy:0,stop:0 {tint},stop:0.74 #ffffff);}}
        """)

        body = QVBoxLayout(self)
        body.setContentsMargins(18, 17, 18, 16)
        body.setSpacing(0)
        body.addLayout(self._identity())
        body.addSpacing(10)
        body.addWidget(self._tags())
        body.addSpacing(12)
        self.fields = QBoxLayout(QBoxLayout.TopToBottom)
        self.fields.setSpacing(10)
        self.fields.addWidget(self._network())
        self._add_times(self.fields)
        body.addLayout(self.fields)
        body.addSpacing(14)
        body.addLayout(self._actions())
        self.update_exit()
        self.update_times()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        wide = event.size().width() >= 760
        direction = QBoxLayout.LeftToRight if wide else QBoxLayout.TopToBottom
        if self.fields.direction() != direction:
            self.fields.setDirection(direction)
            self.fields.setSpacing(24 if wide else 10)
            for i in range(self.fields.count()):
                self.fields.setStretch(i, int(wide))
            self.layout().invalidate()
            self._fit_height()

    def _fit_height(self):
        base = self.WIDE_HEIGHT if self.fields.direction() == QBoxLayout.LeftToRight else self.CARD_HEIGHT
        self.setMinimumHeight(max(base, self.layout().minimumSize().height()))

    def _identity(self):
        row = QHBoxLayout()
        row.setSpacing(12)
        halo = QFrame()
        halo.setObjectName("avatarFrame")
        halo.setFixedSize(46, 46)
        halo.setStyleSheet("QFrame#avatarFrame {background:rgba(255,255,255,200);"
                           "border:1px solid #fff;border-radius:15px;}")
        inset = QHBoxLayout(halo)
        inset.setContentsMargins(0, 0, 0, 0)
        self.mark = account_avatar(self.account, self.display_name)
        if self.mark is None:
            self.mark = icon_label(QIcon(), size=19)
            self.mark.setObjectName("serviceMark")
            self.mark.setFixedSize(30, 30)
        else:
            self.mark.setFixedSize(38, 38)
        self.mark.setAlignment(Qt.AlignCenter)
        inset.addWidget(self.mark, 0, Qt.AlignCenter)
        row.addWidget(halo)
        identity = QVBoxLayout()
        identity.setSpacing(1)
        name = QHBoxLayout()
        name.setSpacing(8)
        title = _ElidedLabel(self.display_name, "cardName")
        name.addWidget(title)
        if self.current:
            name.addWidget(_label("当前", "cardStatus"), 0, Qt.AlignVCenter)
            name.addStretch()
        identity.addLayout(name)
        detail = self.target.title + ("  ·  " + self.note if self.note else "")
        client = _ElidedLabel(detail, "defaultClient")
        client.setAccessibleName("默认启动 " + detail)
        identity.addWidget(client)
        row.addLayout(identity, 1)
        choice = self.selector = Choice()
        choice.setObjectName("cardProduct")
        choice.setAccessibleName("查看服务时间")
        choice.setToolTip("选择此卡显示的服务记录")
        for key, name in PRODUCTS.items():
            choice.addItem(name, key)
        choice.setCurrentIndex(choice.findData(self.product))
        option_width = max(choice.fontMetrics().horizontalAdvance(name) for name in PRODUCTS.values())
        choice.setFixedSize(max(104, option_width + 46), 32)
        row.addWidget(choice)
        self._update_mark()
        choice.currentIndexChanged.connect(self._choose_product)
        return row

    def _update_mark(self):
        glyph, ink, tint, rim = _BRANDS[self.product]
        self.selector.setStyleSheet(f"""
            QComboBox#cardProduct {{color:{ink};border-color:{rim};}}
            QComboBox#cardProduct:hover {{background:{tint};border-color:{ink};}}
            QComboBox#cardProduct:focus {{border-color:#4956cf;}}
        """)
        if self.mark.objectName() == "accountAvatar":
            return
        self.mark.setStyleSheet(f"QLabel#serviceMark {{background:{tint};border-radius:8px;}}")
        self.mark.setGlyph(icon(glyph, ink, 19))
        self.update()

    def _choose_product(self):
        self.product = self.selector.currentData()
        self._update_mark()
        self.update_times()
        if self.on_product:
            self.on_product(self.owner, self.product)

    def _tags(self):
        tags = QWidget()
        tags.setFixedHeight(24)
        upper = QHBoxLayout(tags)
        upper.setContentsMargins(0, 0, 0, 0)
        upper.setSpacing(5)
        chips = TagChips(self.manager, self.owner)
        if self.discreet:
            for chip in chips.findChildren(QPushButton, "tagChip"):
                chip.setAccessibleName(f"{self.display_name}，编辑标签，{chip.caption}")
        upper.addWidget(chips, 1)
        if self.shared > 1:
            reminder = _label(f"{self.shared} 个账号指定同一 IP", "sharedExit")
            reminder.setToolTip("多个账号指定了相同的预期出口 IP。请核对线路配置，实际出口以核验结果为准。")
            upper.addWidget(reminder, 0, Qt.AlignVCenter)
        return tags

    def _network(self):
        route = self.account.get("route", "chain")
        node = self.account.get("residential") or {}
        if route == "subscription":
            detail = "固定节点" if self.account.get("front") else "自动选点"
        elif route == "chain":
            front = "固定前置" if self.account.get("front") else "自动前置"
            detail = (protocol(node) + " · " if node else "") + front
        else:
            detail = protocol(node)

        network = QFrame()
        network.setObjectName("networkFields")
        fields = QVBoxLayout(network)
        fields.setContentsMargins(0, 0, 0, 0)
        fields.setSpacing(8)
        main = QHBoxLayout()
        main.setSpacing(6)
        main.addWidget(_glyph("route", "#5967ba", 18))
        route_name = _label(ROUTE_LABELS[route], "cardRoute")
        sub = by_id(self.manager.state["subscriptions"], self.account.get("sub"))
        if sub and not self.discreet and not self.manager.state.get("privacy", True):
            route_name.setToolTip("<qt>" + escape(safe_alias(sub["name"], "订阅")) + "</qt>")
        main.addWidget(route_name)
        main.addStretch()
        main.addWidget(_glyph("link", "#7787aa", 14))
        main.addWidget(_label(detail, "routeDetail"))
        fields.addLayout(main)
        address = QHBoxLayout()
        address.setSpacing(6)
        address.addWidget(_glyph("globe", "#4b8d9b", 18))
        self.exit_pin = _label("", "accountPin")
        address.addWidget(self.exit_pin)
        address.addStretch()
        address.addWidget(self._connection_status())
        fields.addLayout(address)
        fields.addWidget(self._trend_button())
        return network

    def _trend_button(self):
        self.trend = QPushButton()
        self.trend.setObjectName("cardTrend")
        self.trend.setCursor(Qt.PointingHandCursor)
        self.trend.setFixedHeight(34)
        line = QHBoxLayout(self.trend)
        line.setContentsMargins(10, 0, 8, 0)
        line.setSpacing(6)
        self.curve = MiniTrend()
        self.curve.setFixedWidth(86)
        self.latency = _label("", "tileLatency")
        self.passed = _label("", "tilePassed")
        elements = (icon_label("signal", "#6476c6", 14), self.latency, None,
                    self.curve, None, self.passed, icon_label(_symbol("next", "#8191af", 13), size=13))
        for part in elements:
            if part is None:
                line.addStretch()
            else:
                part.setAttribute(Qt.WA_TransparentForMouseEvents)
                line.addWidget(part)
        self.trend.clicked.connect(self._show_trend)
        return self.trend

    def _update_trend(self, account):
        values = account.get("route_samples", [])
        stats = summary(values)
        self.curve.set_samples(values)
        ms = stats["latency_ms"]
        self.latency.setText(f"{ms} ms" if ms is not None else ("暂无耗时" if values else "线路趋势"))
        self.passed.setText(f"通过率 {stats['rate']}%" if values else "暂无记录")
        info = (f"最近 {stats['count']} 次记录，通过 {stats['passed']} 次。"
                + (f"本次双点 HTTPS 平均响应 {ms} 毫秒。" if ms is not None else "")
                if values else "核验出口后查看 HTTPS 延迟与核验通过率。")
        self.trend.setAccessibleName(f"线路趋势，{info}")
        self.trend.setToolTip(info + "点击查看详情。")

    def _show_trend(self):
        account = by_id(self.manager.state["accounts"], self.owner)
        if not account or self.manager.closing:
            return
        dialog = TrendDialog(self.manager, account)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def _add_times(self, layout):
        def time_row(caption, icon_widget, heading_id, stamp_id, remaining_id, parent):
            parent.setProperty("timeField", True)
            parent.setCursor(Qt.PointingHandCursor)
            parent.clicked.connect(lambda: self.manager.edit_card_times(self.owner, self.product))
            parent.setToolTip("编辑额度和会员时间")
            line = QVBoxLayout(parent)
            line.setContentsMargins(11, 8, 8, 7)
            line.setSpacing(2)
            heading = QHBoxLayout()
            heading.setSpacing(5)
            heading.addWidget(icon_widget)
            heading.addWidget(_label(caption, heading_id))
            heading.addStretch()
            if parent is self.reset_strip:
                heading.addWidget(self.week)
            line.addLayout(heading)
            stamp = _label("", stamp_id)
            remaining = _label("", remaining_id)
            line.addWidget(remaining)
            line.addWidget(stamp)
            line.addStretch()
            for part in parent.findChildren(QLabel):
                part.setAttribute(Qt.WA_TransparentForMouseEvents)
            return stamp, remaining

        cols = QHBoxLayout()
        cols.setSpacing(10)
        self.week = ResetWeek()
        self.week.setAttribute(Qt.WA_TransparentForMouseEvents)
        reset = self.reset_strip = QPushButton()
        reset.setObjectName("resetStrip")
        reset.setMinimumHeight(86)
        self.reset_time, self.reset_remaining = time_row(
            "额度重置", icon_label("refresh", "#5962c5", 16), "sectionHeading",
            "cardResetTime", "cardResetRemaining", reset)
        cols.addWidget(reset, 1)
        self.member_strip = QPushButton()
        self.member_strip.setObjectName("memberStrip")
        self.member_strip.setMinimumHeight(86)
        self.calendar = _glyph("calendar", "#75839c", 15)
        self.expiry_time, self.expiry_remaining = time_row(
            "会员到期", self.calendar, "memberHeading", "cardExpiryTime", "cardExpiryRemaining",
            self.member_strip)
        cols.addWidget(self.member_strip, 1)
        layout.addLayout(cols)

    def update_times(self):
        record = self.account.get("service_times", {}).get(self.product, {})
        for key, absolute, relative in (
            ("reset", self.reset_time, self.reset_remaining),
            ("expiry", self.expiry_time, self.expiry_remaining),
        ):
            stamp, remaining = display_time(key, record.get(key))
            absolute.setText(stamp if remaining else "")
            absolute.setVisible(bool(remaining))
            relative.setText(remaining or "未记录")
            control = self.reset_strip if key == "reset" else self.member_strip
            caption = "用量下次重置" if key == "reset" else "会员有效至"
            control.setAccessibleName(f"编辑{PRODUCTS[self.product]} {caption}，{stamp} {remaining}")
            control.setEnabled(not self.manager.pending_account and not self.manager.closing)
            if relative.property("recorded") != bool(remaining):
                relative.setProperty("recorded", bool(remaining))
                control.setProperty("recorded", bool(remaining))
                _restyle(control)
                _restyle(relative)
            absolute.setToolTip("手动记录 · 本地时间" if remaining else "")
        value = record.get("reset")
        self.week.set_day(datetime.fromtimestamp(value).date() if value is not None else None)
        self.reset_strip.setToolTip((self.week.accessibleName() + "\n" if value is not None else "") +
                                    "编辑额度和会员时间")
        expiry = record.get("expiry")
        state = "normal"
        if expiry is not None:
            days = self.manager.state.get("reminders", {}).get("days", DEFAULT_DAYS)
            _, stage, _ = describe_expiry(expiry, datetime.now(), days)
            state = "past" if stage == "expired" else "normal" if stage == "later" else "soon"
        if self.member_strip.property("expiryState") != state:
            self.member_strip.setProperty("expiryState", state)
            for item in (self.member_strip, *self.member_strip.findChildren(QLabel)):
                _restyle(item)
            ink = {"normal": "#228679", "soon": "#bf7028", "past": "#b55145"}[state]
            self.calendar.setGlyph(_symbol("calendar", ink, 15))
        self._fit_height()

    def _connection_status(self):
        self.details = QPushButton()
        self.details.setObjectName("cardExitDetails")
        self.details.setToolTip("查看最近一次出口核验")
        self.details.setCursor(Qt.PointingHandCursor)
        self.details.clicked.connect(self._show_exit)
        layout = QHBoxLayout(self.details)
        layout.setContentsMargins(6, 1, 4, 1)
        layout.setSpacing(4)
        self.exit_icon = _glyph("clock", "#8290a6", 14)
        self.exit_status = _label("", "networkStatus")
        arrow = icon_label(_symbol("next", "#8191af", 13), size=13)
        for part in (self.exit_icon, self.exit_status, arrow):
            part.setAttribute(Qt.WA_TransparentForMouseEvents)
            layout.addWidget(part)
        return self.details

    def update_exit(self):
        window = self.manager
        account = by_id(window.state["accounts"], self.owner)
        if not account:
            return
        mode = window.mode if window.account_id == self.owner else "idle"
        live = mode == "up" and window.actual
        ip = window.actual if live else account.get("expected")
        if ip:
            masked = self.discreet or window.state.get("privacy", True)
            pin = ("实测 " if live else "预期 ") + ("IP 已隐藏" if masked else ip)
        else:
            pin = "每次启动锁定 IP"
        self.exit_pin.setText(pin)
        self._update_trend(account)
        status, ink = card_summary(account, mode, mode == "up" and window.rechecking)
        # Keep long historical dates out of the IP column on narrow cards.
        caption, sep, stamp = status.partition("  ")
        self.exit_status.setText(caption + sep + stamp.partition(" ")[0])
        self.details.setToolTip(f"{status}\n查看最近一次出口核验")
        self.exit_status.setStyleSheet(f"color:{ink};")
        self.exit_icon.setGlyph(icon("shield" if live else "clock", ink, 14))
        self.details.setAccessibleName(f"查看出口核验，{status}")
        self.details.setMinimumWidth(self.details.layout().sizeHint().width() + 2)
        if self.current:
            configure_probe_button(self.probe, window, self.owner)

    def _show_exit(self):
        account = by_id(self.manager.state["accounts"], self.owner)
        if not account or self.manager.closing:
            return
        dialog = ExitDetails(self.manager, account)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def update_primary(self):
        window = self.manager
        self.primary.setEnabled(not window.pending_account and not window.closing
                                and window.mode not in ("stopping", "stop_failed"))

    def _actions(self):
        window = self.manager
        row = QHBoxLayout()
        row.setSpacing(8)
        if self.current:
            self.probe = _action("", "cardCheckExit", "refresh", lambda: window.probe_account_exit(self.owner),
                                 ink="#4b66b2")
            self.probe.setMinimumWidth(76)
        row.addWidget(_action("配置 IP", "cardConfigure", "route", lambda: window.account_form(existing=self.account)))
        if self.current:
            primary = _action("查看概览", "cardPrimary", "open", lambda: window.goto(0), ink="#ffffff")
        else:
            primary = _action("切换账号", "cardPrimary", "swap", lambda: window.switch(self.owner))
        self.primary = primary
        self.update_primary()
        primary.setMinimumWidth(95)
        more = _action("", "cardMore", "more")
        more.setAccessibleName("更多")
        more.setToolTip("更多操作")
        more.setFixedWidth(35)
        menu = QMenu(more)
        menu.addAction(icon("user"), "备注与头像", lambda: edit_extras(window, self.owner, self.display_name))
        menu.addAction(icon("clock"), "编辑时间", lambda: window.edit_card_times(self.owner, self.product))
        menu.addAction(icon("tag"), "编辑标签", lambda: edit_tags(window, self.owner))
        menu.addSeparator()
        menu.addAction(icon("copy"), "复制线路配置", lambda: window.copy_route(self.account))
        menu.addAction(icon("lock"), "隔离详情", lambda: window.isolation_details(self.account))
        menu.addSeparator()
        menu.addAction("移除账号", lambda: window.remove_account(self.account))
        more.setMenu(menu)
        row.addWidget(more)
        row.addStretch()
        if self.current:
            row.addWidget(self.probe)
        row.addWidget(primary)
        return row
