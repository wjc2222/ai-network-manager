"""Native account cards with per-account route and service records."""
from datetime import datetime
from html import escape

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter
from PySide6.QtWidgets import (
    QDialog, QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel, QMenu,
    QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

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
    "claude": ("app", "#b65f42", "#faede5"),
    "gemini": ("spark", "#5b63c5", "#eeedfc"),
    "gpt": ("chat", "#246960", "#e1f0eb"),
    "antigravity": ("gravity", "#3f7091", "#e6eff5"),
}

_EXTRA = {
    "next": '<path d="M9 5.5 14.6 11a1.4 1.4 0 0 1 0 2L9 18.5" stroke-width="2.2"/>',
    "calendar": '<rect x="3.7" y="5" width="16.6" height="15.5" rx="3"/><path d="M7.8 3v4m8.4-4v4M4 10h16m-12 4h3"/>',
}

_STYLE = """
QFrame#accountTile {background:#fff;border:1px solid #dfe4ec;border-radius:15px;}
QFrame#accountTile[currentAccount="true"] {border-color:#a4b3e5;}
QFrame#accountTile QLabel {background:transparent;border:none;color:#49566c;font-size:13px;}
QFrame#accountTile QLabel#cardName {color:#192236;font-size:17px;font-weight:650;}
QComboBox#cardProduct {min-height:18px;padding:0 2px 0 9px;border:1px solid #e1e5ed;
    border-radius:8px;background:#fff;font-size:12px;color:#384559;font-weight:550;}
QComboBox#cardProduct:hover,QComboBox#cardProduct:focus {border-color:#8395da;background:#f3f6ff;}
QComboBox#cardProduct::drop-down {width:22px;}
QFrame#accountTile QLabel#fieldCaption,QFrame#accountTile QLabel#routeDetail,
QFrame#accountTile QLabel#defaultClient {color:#606e83;font-size:12px;}
QFrame#accountTile QLabel#cardRoute {font-size:13px;font-weight:600;color:#2b374c;}
QFrame#networkFields {background:#f5f7fa;border:0;border-radius:11px;}
QPushButton#profileChip {background:transparent;color:#606e83;font-size:12px;border:1px solid transparent;
    border-radius:8px;padding:0px 4px;min-height:23px;}
QPushButton#profileChip:hover {background:#f0f4ff;border-color:#d5dff5;}
QFrame#accountTile QLabel#accountPin {color:#364458;font-size:13px;font-weight:500;}
QFrame#accountTile QPushButton#cardTrend {border:1px solid transparent;background:transparent;padding:0;min-height:24px;border-radius:7px;}
QFrame#accountTile QPushButton#cardTrend:hover {background:#e9effd;}
QFrame#accountTile QPushButton#cardTrend:focus {border-color:#889ade;}
QFrame#accountTile QPushButton#cardTrend:pressed {background:#dce5ff;}
QFrame#accountTile QLabel#tileLatency {font-size:14px;color:#25334c;font-weight:600;}
QFrame#accountTile QLabel#tilePassed {color:#39485d;font-size:12px;font-weight:500;}
QFrame#accountTile QLabel#sectionHeading,QFrame#accountTile QLabel#memberHeading {
    color:#566479;font-weight:500;font-size:13px;}
QFrame#accountTile QLabel#cardResetTime,QFrame#accountTile QLabel#cardExpiryTime {
    color:#677489;font-size:12px;}
QFrame#accountTile QLabel#cardResetRemaining,QFrame#accountTile QLabel#cardExpiryRemaining {
    color:#202e44;font-size:15px;font-weight:600;}
QFrame#accountTile QLabel#cardResetRemaining[recorded="false"],
QFrame#accountTile QLabel#cardExpiryRemaining[recorded="false"] {color:#74839c;font-size:13px;font-weight:500;}
QFrame#accountTile QPushButton[timeField="true"] {background:transparent;border:1px solid transparent;
    min-height:80px; padding:0; border-radius:8px;}
QFrame#accountTile QPushButton[timeField="true"]:hover {background:#f3f6fc;}
QFrame#accountTile QPushButton[timeField="true"]:focus {border-color:#8698d1;}
QFrame#accountTile QPushButton[timeField="true"]:pressed {background:#e5ebfa;}
QFrame#accountTile QPushButton#memberStrip[expiryState="soon"] QLabel#cardExpiryRemaining {color:#ae5b12;}
QFrame#accountTile QPushButton#memberStrip[expiryState="past"] QLabel#cardExpiryRemaining {color:#b33c32;}
QFrame#tileDivider {background:#e5e9ef;border:0;}
QFrame#accountTile QLabel#cardStatus {color:#475bb0;font-size:12px;font-weight:550;}
QFrame#accountTile QLabel#activeDot {background:#556bc3;border-radius:3px;}
QFrame#accountTile QLabel#networkStatus {color:#63718a;font-size:12px;}
QFrame#accountTile QPushButton#cardExitDetails {padding:0;min-height:24px;border:1px solid transparent;
    border-radius:7px;background:transparent;}
QFrame#accountTile QPushButton#cardExitDetails:hover {background:#eef3fc;}
QFrame#accountTile QPushButton#cardExitDetails:focus {border-color:#8c9fd4;}
QFrame#accountTile QPushButton#cardExitDetails:pressed {background:#e0e7f9;}
QFrame#accountTile QPushButton#cardCheckExit {padding:0 7px;min-height:34px;border-radius:8px;
    background:#fff;border:1px solid #dce2eb;color:#384962;font-size:13px;}
QFrame#accountTile QPushButton#cardCheckExit:enabled:hover {background:#e6edff;border-color:#b6c5ee;}
QFrame#accountTile QPushButton#cardCheckExit:enabled:focus {border-color:#7288ca;}
QFrame#accountTile QPushButton#cardCheckExit:enabled:pressed {background:#d9e3fd;}
QFrame#accountTile QPushButton#cardCheckExit:disabled {background:#f4f5f8;border-color:#e8ebf2;color:#798498;}
QFrame#accountTile QPushButton#cardPrimary,QPushButton#cardConfigure,QPushButton#cardMore {
    min-height:34px;border-radius:8px;background:transparent;border:1px solid transparent;
    color:#48566c;padding:0 6px;font-size:13px;}
QFrame#accountTile QPushButton#cardPrimary {background:#edf0fc;color:#4053a0;border-color:#e3e8f9;font-weight:600;padding:0 10px;}
QFrame#accountTile[currentAccount="true"] QPushButton#cardPrimary {background:#495cbb;border-color:#495cbb;color:#ffffff;}
QFrame#accountTile[currentAccount="true"] QPushButton#cardPrimary:hover {background:#3d50a4;color:#ffffff;}
QFrame#accountTile[currentAccount="true"] QPushButton#cardPrimary:disabled {background:#eceff3;color:#8793a5;border-color:#dce1e7;}
QFrame#accountTile QPushButton#cardPrimary:hover,QPushButton#cardConfigure:hover,QPushButton#cardMore:hover {
    background:#e1e7f7;border-color:#c5d0e9;}
QFrame#accountTile QPushButton:disabled {background:#f2f3f5;color:#8e96a6;}
QFrame#accountTile QPushButton:focus {border-color:#8898cd;}
QFrame#accountTile QPushButton#cardPrimary:enabled:focus,
QFrame#accountTile QPushButton#cardConfigure:enabled:focus,
QFrame#accountTile QPushButton#cardMore:enabled:focus,
QFrame#accountTile QPushButton#profileChip:enabled:focus {border-color:#7489c5;}
QFrame#accountTile QPushButton#cardPrimary:enabled:pressed,
QFrame#accountTile QPushButton#cardConfigure:enabled:pressed,
QFrame#accountTile QPushButton#cardMore:enabled:pressed,
QFrame#accountTile QPushButton#profileChip:enabled:pressed {background:#d5dff4;border-color:#a0b0d7;}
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


class _AccountName(QLabel):
    def __init__(self, name):
        super().__init__()
        self.full_name = name
        self.setTextFormat(Qt.PlainText)
        self.setObjectName("cardName")
        self.setAccessibleName(name)
        self.setText(name)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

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
        shell.add_owner(account["name"])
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
    CARD_HEIGHT = 418

    def __init__(self, window, account, product=None, on_product=None):
        super().__init__(window)
        self.manager, self.account = window, account
        self.owner = account["id"]
        self.on_product = on_product
        self.current = self.owner == window.state["selected"]
        target = account.get("target", window.state.get("target", "desktop"))
        self.target = TARGETS[target]
        self.product = product if product in PRODUCTS else product_for(target)
        self.setObjectName("accountTile")
        self.setProperty("accountId", self.owner)
        self.setProperty("currentAccount", self.current)
        self.setAccessibleName(account["name"])
        self.setMinimumWidth(332)
        self.setMinimumHeight(self.CARD_HEIGHT)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.setStyleSheet(_STYLE)
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(16)
        shadow.setOffset(0, 3)
        shadow.setColor(QColor(28, 40, 67, 20 if self.current else 12))
        self.setGraphicsEffect(shadow)

        body = QVBoxLayout(self)
        body.setContentsMargins(17, 17, 17, 13)
        body.setSpacing(0)
        body.addLayout(self._identity())
        body.addSpacing(12)
        body.addLayout(self._network())
        body.addSpacing(12)
        self._add_times(body)
        body.addSpacing(12)
        line = QFrame()
        line.setObjectName("tileDivider")
        line.setFixedHeight(1)
        body.addWidget(line)
        body.addSpacing(11)
        body.addLayout(self._actions())
        self.update_exit()
        self.update_times()

    def _identity(self):
        row = QHBoxLayout()
        row.setSpacing(10)
        self.mark = icon_label(QIcon(), size=19)
        self.mark.setObjectName("serviceMark")
        self.mark.setFixedSize(30, 30)
        self.mark.setAlignment(Qt.AlignCenter)
        row.addWidget(self.mark)
        identity = QVBoxLayout()
        identity.setSpacing(1)
        identity.addWidget(_AccountName(self.account["name"]))
        client = _label(self.target.title, "defaultClient")
        client.setAccessibleName("默认启动 " + self.target.title)
        client.setToolTip("默认启动 " + self.target.title)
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
        choice.setFixedSize(max(96, option_width + 46), 28)
        row.addWidget(choice)
        self._update_mark()
        choice.currentIndexChanged.connect(self._choose_product)
        return row

    def _update_mark(self):
        glyph, ink, tint = _BRANDS[self.product]
        self.mark.setStyleSheet(f"QLabel#serviceMark {{background:{tint};border-radius:8px;}}")
        self.mark.setGlyph(icon(glyph, ink, 19))
        self.update()

    def _choose_product(self):
        self.product = self.selector.currentData()
        self._update_mark()
        self.update_times()
        if self.on_product:
            self.on_product(self.owner, self.product)

    def _network(self):
        body = QVBoxLayout()
        body.setSpacing(12)
        tags = QWidget()
        tags.setFixedHeight(24)
        upper = QHBoxLayout(tags)
        upper.setContentsMargins(0, 0, 0, 0)
        upper.setSpacing(5)
        upper.addWidget(TagChips(self.manager, self.owner), 1)
        if self.current:
            dot = _label("", "activeDot")
            dot.setFixedSize(6, 6)
            upper.addWidget(dot)
            upper.addWidget(_label("当前账号", "cardStatus"))
        body.addWidget(tags)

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
        fields.setContentsMargins(12, 10, 12, 8)
        fields.setSpacing(6)
        main = QHBoxLayout()
        main.setSpacing(6)
        main.addWidget(_glyph("route", "#687b9d", 15))
        route_name = _label(ROUTE_LABELS[route], "cardRoute")
        sub = by_id(self.manager.state["subscriptions"], self.account.get("sub"))
        if sub and not self.manager.state.get("privacy", True):
            route_name.setToolTip("<qt>" + escape(safe_alias(sub["name"], "订阅")) + "</qt>")
        main.addWidget(route_name)
        main.addStretch()
        main.addWidget(_glyph("link", "#7787aa", 14))
        main.addWidget(_label(detail, "routeDetail"))
        fields.addLayout(main)
        address = QHBoxLayout()
        address.setSpacing(6)
        address.addWidget(_glyph("globe", "#7586a6", 15))
        address.addWidget(_label("订阅出口" if route == "subscription" else "家宽出口", "fieldCaption"))
        address.addStretch()
        self.exit_pin = _label("", "accountPin")
        address.addWidget(self.exit_pin)
        fields.addLayout(address)
        rule = QFrame()
        rule.setObjectName("tileDivider")
        rule.setFixedHeight(1)
        fields.addWidget(rule)
        fields.addWidget(self._trend_button())
        fields.addLayout(self._connection_status())
        body.addWidget(network)
        return body

    def _trend_button(self):
        self.trend = QPushButton()
        self.trend.setObjectName("cardTrend")
        self.trend.setCursor(Qt.PointingHandCursor)
        self.trend.setFixedHeight(30)
        line = QHBoxLayout(self.trend)
        line.setContentsMargins(1, 0, 3, 0)
        line.setSpacing(6)
        self.curve = MiniTrend()
        self.curve.setFixedWidth(112)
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
        self.passed.setText(f"通过率 {stats['rate']}%" if values else "暂无样本")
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
            line.setContentsMargins(5, 5, 2, 3)
            line.setSpacing(5)
            heading = QHBoxLayout()
            heading.setSpacing(5)
            heading.addWidget(icon_widget)
            heading.addWidget(_label(caption, heading_id))
            if parent is self.reset_strip:
                heading.addWidget(self.week)
            heading.addStretch()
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
        reset.setMinimumHeight(78)
        self.reset_time, self.reset_remaining = time_row(
            "额度重置", icon_label("refresh", "#75839c", 15), "sectionHeading",
            "cardResetTime", "cardResetRemaining", reset)
        cols.addWidget(reset, 1)
        rule = QFrame()
        rule.setObjectName("tileDivider")
        rule.setFixedSize(1, 57)
        cols.addWidget(rule, 0, Qt.AlignVCenter)
        self.member_strip = QPushButton()
        self.member_strip.setObjectName("memberStrip")
        self.member_strip.setMinimumHeight(78)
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
            ink = {"normal": "#687caa", "soon": "#b17531", "past": "#b55145"}[state]
            self.calendar.setGlyph(_symbol("calendar", ink, 15))
        self.setMinimumHeight(max(self.CARD_HEIGHT, self.layout().minimumSize().height()))

    def _connection_status(self):
        row = QHBoxLayout()
        row.setSpacing(5)
        self.details = QPushButton()
        self.details.setObjectName("cardExitDetails")
        self.details.setToolTip("查看最近一次出口核验")
        self.details.setCursor(Qt.PointingHandCursor)
        self.details.clicked.connect(self._show_exit)
        layout = QHBoxLayout(self.details)
        layout.setContentsMargins(2, 1, 3, 1)
        layout.setSpacing(4)
        self.exit_icon = _glyph("clock", "#8290a6", 14)
        self.exit_status = _label("", "networkStatus")
        arrow = icon_label(_symbol("next", "#8191af", 13), size=13)
        for part in (self.exit_icon, self.exit_status, arrow):
            part.setAttribute(Qt.WA_TransparentForMouseEvents)
            layout.addWidget(part)
        row.addWidget(self.details)
        row.addStretch()
        profile = _action("隔离详情", "profileChip", "lock", lambda: self.manager.isolation_details(self.account))
        row.addWidget(profile)
        return row

    def update_exit(self):
        window = self.manager
        account = by_id(window.state["accounts"], self.owner)
        if not account:
            return
        mode = window.mode if window.account_id == self.owner else "idle"
        live = mode == "up" and window.actual
        if live:
            pin = "实测 " + window.ip_text(window.actual)
        elif account.get("expected"):
            pin = "预期 " + window.ip_text(account["expected"])
        else:
            pin = "每次启动锁定 IP"
        self.exit_pin.setText(pin)
        self._update_trend(account)
        status, ink = card_summary(account, mode, mode == "up" and window.rechecking)
        self.exit_status.setText(status)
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
            primary = _action("打开工作区", "cardPrimary", "open", lambda: window.goto(0), ink="#ffffff")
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
        menu.addAction("编辑时间", lambda: window.edit_card_times(self.owner, self.product))
        menu.addAction("编辑标签", lambda: edit_tags(window, self.owner))
        menu.addAction("隔离详情", lambda: window.isolation_details(self.account))
        menu.addSeparator()
        menu.addAction("移除账号", lambda: window.remove_account(self.account))
        more.setMenu(menu)
        row.addWidget(more)
        row.addStretch()
        if self.current:
            row.addWidget(self.probe)
        row.addWidget(primary)
        return row
