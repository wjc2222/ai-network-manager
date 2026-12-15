"""Local expiry reminders. The only remote data is an optional existing import header."""
from dataclasses import dataclass, replace
from datetime import date, datetime
from hashlib import sha256
import re

from PySide6.QtCore import QDate, QObject, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (QApplication, QCheckBox, QDateEdit, QDialog,
                               QPushButton, QSizePolicy, QSpinBox, QSystemTrayIcon,
                               QVBoxLayout)

from . import APP_NAME
from .dialog_shell import DialogShell, form_section
from .entitlements import PRODUCTS, edit_card_times
from .theme import Toggle, _paint_chevron, button, icon, icon_label, label, row


DEFAULT_DAYS = 7
_COLORS = {"expired": ("#a84232", "#ffebe8"), "later": ("#465aa1", "#edf2ff"),
           "empty": ("#5265a7", "#edf2ff")}
_SOON = ("#925412", "#fff0d8")


def _valid_date(raw):
    try:
        day = date.fromisoformat(raw)
        return day.isoformat() == raw and 2000 <= day.year <= 2099
    except (TypeError, ValueError):
        return False


def _valid_instant(raw):
    return type(raw) is int and 946684800 <= raw <= 4102444799


def validate_reminders(state):
    settings = state.get("reminders", {})
    if not isinstance(settings, dict):
        raise ValueError("到期提醒设置无效。")
    days = settings.get("days", DEFAULT_DAYS)
    seen = settings.get("seen", [])
    if (type(settings.get("enabled", True)) is not bool or type(days) is not int or not 0 <= days <= 90
            or ("last" in settings and not _valid_date(settings["last"]))
            or not isinstance(seen, list)
            or any(not isinstance(x, str) or not re.fullmatch("[0-9a-f]{64}", x) for x in seen)):
        raise ValueError("请核对到期提醒设置。")
    for sub in state["subscriptions"]:
        if "expiry" not in sub and "expiry_source" not in sub:
            continue
        raw = sub.get("expiry")
        origin = sub.get("expiry_source", "manual")
        if origin == "header" and sub.get("source") == "url" and _valid_instant(raw):
            continue
        if origin == "node" and sub.get("source") in ("file", "url") and _valid_date(raw):
            continue
        if (origin == "verge" and sub.get("source") == "file" and sub.get("verge_uid")
                and (_valid_date(raw) or _valid_instant(raw))):
            continue
        if origin != "manual" or not (_valid_date(raw) or _valid_instant(raw)):
            raise ValueError("订阅到期时间无效。")


def apply_subscription_expiry(sub, metadata):
    """Keep an existing manual override or the last known date on missing headers."""
    if "expiry" in sub and sub.get("expiry_source", "manual") == "manual":
        return
    if sub.get("source") == "url" and _valid_instant(metadata.get("expiry")):
        sub.update(expiry=metadata["expiry"], expiry_source="header")
    elif (sub.get("source") in ("file", "url") and _valid_date(metadata.get("node_expiry"))
          and ("expiry" not in sub or sub.get("expiry_source") == "node")):
        sub.update(expiry=metadata["node_expiry"], expiry_source="node")


@dataclass(frozen=True)
class Expiry:
    owner: str
    product: str  # empty for a Clash subscription
    name: str
    raw: int | str
    stamp: str
    stage: str
    status: str

    def key(self):
        return sha256(f"{self.owner}|{self.product}|{self.raw}|{self.stage}".encode()).hexdigest()


def describe_expiry(raw, now, days):
    if type(raw) is int:
        # Resolve the target in the OS timezone, including DST at its own instant.
        target = datetime.fromtimestamp(raw, now.tzinfo)
        day = target.date()
        stamp = target.strftime("%Y-%m-%d %H:%M")
        expired = raw <= now.timestamp()
    else:
        day = date.fromisoformat(raw)
        stamp = raw
        expired = day < now.date()
    distance = (day - now.date()).days
    if expired:
        return stamp, "expired", "已到期"
    if distance == 0:
        return stamp, "today", "今天到期"
    return stamp, "soon" if distance <= days else "later", f"还有 {distance} 天"


def expiry_records(state, now=None):
    now = now or datetime.now()
    days = state.get("reminders", {}).get("days", DEFAULT_DAYS)
    records = []
    for account in state["accounts"]:
        for product, values in account.get("service_times", {}).items():
            if "expiry" in values:
                raw = values["expiry"]
                records.append(Expiry(account["id"], product, account["name"], raw, *describe_expiry(raw, now, days)))
    for sub in state["subscriptions"]:
        if "expiry" in sub:
            raw = sub["expiry"]
            records.append(Expiry(sub["id"], "", sub["name"], raw, *describe_expiry(raw, now, days)))
    return sorted(records, key=lambda x: (x.stage != "expired", x.stamp, x.name, x.product))


class ReminderManager(QObject):
    changed = Signal()

    def __init__(self, window, *, notify=False):
        super().__init__(window)
        self.window = window
        self.notify = notify and QApplication.platformName() not in ("offscreen", "minimal")
        self.refresh()
        if self.notify and window.tray:
            window.tray.messageClicked.connect(self.open_center)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(5000)

    def refresh(self, now=None):
        self.records = expiry_records(self.window.state, now)
        self.by_subscription = {item.owner: item for item in self.records if not item.product}
        self.enabled = self.window.state.get("reminders", {}).get("enabled", True)
        self.count = sum(x.stage != "later" for x in self.records) if self.enabled else 0
        self.changed.emit()

    def tick(self, now=None):
        if self.timer.interval() != 60000:
            self.timer.setInterval(60000)
        win = self.window
        if win.closing:
            return
        now = now or datetime.now()
        self.refresh(now)
        if (not self.notify or not self.count or not 8 <= now.hour < 22 or not 2000 <= now.year <= 2099
                or not win.tray or not win.tray.isVisible() or not QSystemTrayIcon.supportsMessages()
                or QApplication.activeModalWidget() or win.pending_account):
            return
        self._notify_once(now.date().isoformat())

    def _notify_once(self, day):
        win = self.window
        settings = win.state.setdefault("reminders", {})
        if settings.get("last") == day:
            return
        due = [item for item in self.records if item.stage != "later"]
        keys = {item.key() for item in due}
        if keys.issubset(settings.get("seen", [])):
            return
        expired = sum(x.stage == "expired" for x in due)
        parts = []
        if expired:
            parts.append(f"{expired} 项已到期")
        if len(due) > expired:
            parts.append(f"{len(due) - expired} 项即将到期")
        win.tray.showMessage(APP_NAME + " · 到期提醒", "，".join(parts) + "。点击查看记录。",
                             QSystemTrayIcon.Information, 7000)
        # One digest per local day. A renewal or a new stage becomes eligible again.
        settings.update(last=day, seen=sorted(keys))
        try:
            win.store.save(win.state)
        except (OSError, ValueError):
            win.log("提醒发送记录仅在本次运行中有效。")

    def open_center(self):
        if self.window.closing or QApplication.activeModalWidget():
            return
        if not self.window.isVisible() or self.window.isMinimized():
            self.window.restore_window()
        self.refresh()
        dialog = ReminderCenter(self.window)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()


class _Action(QPushButton):
    """Keep Enter on the focused row from submitting the settings dialog."""
    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and event.modifiers() == Qt.NoModifier:
            event.accept()
            if not event.isAutoRepeat():
                self.click()
            return
        super().keyPressEvent(event)


class ReminderButton(_Action):
    def __init__(self, window):
        super().__init__()
        self.manager = window.reminders
        self.setObjectName("reminderButton")
        self.setMinimumHeight(36)
        self.setCursor(Qt.PointingHandCursor)
        self.setIconSize(QSize(17, 17))
        self.setIcon(icon("bell", "#4658b8", 17))
        self.clicked.connect(self.manager.open_center)
        self.manager.changed.connect(self.refresh)
        self.refresh()

    def refresh(self):
        count = self.manager.count
        text = f"到期提醒  {count}" if self.manager.enabled else "提醒已关"
        self.setText(text)
        self.setAccessibleName(text + "，查看全部到期记录")
        self.setToolTip("查看会员与 Clash 订阅到期时间，调整提醒设置")
        if self.property("due") != bool(count):
            self.setProperty("due", bool(count))
            self.setStyleSheet("""
                QPushButton[due="true"] {color:#4659ac;background:#fff;border-color:#d5ddec;font-weight:600;}
                QPushButton:hover {background:#e0e6ff;border-color:#afbdec;}
                QPushButton:focus {border-color:#6174cf;}
                QPushButton:pressed {background:#d7defc;}
            """)


class _DateEdit(QDateEdit):
    def paintEvent(self, event):
        super().paintEvent(event)
        _paint_chevron(self, 180 if self.calendarWidget().isVisible() else 0)


class SubscriptionDateDialog(QDialog):
    def __init__(self, window, sub):
        super().__init__(window)
        shell = DialogShell(self, "订阅到期时间", "clock", width=480)
        shell.add_owner(window.display_owner(sub["id"], sub["name"], subscription=True) if getattr(window, "discreet", False) else sub["name"])
        self.enabled = QCheckBox("记录到期日期")
        self.enabled.setObjectName("recordSubscriptionExpiry")
        self.edit = _DateEdit()
        self.edit.setObjectName("subscriptionDate")
        self.edit.setAccessibleName("订阅有效至")
        self.edit.setCalendarPopup(True)
        self.edit.setDisplayFormat("yyyy-MM-dd")
        self.edit.setDateRange(QDate(2000, 1, 1), QDate(2099, 12, 31))
        self.edit.setMinimumWidth(146 if self.minimumWidth() < 400 else 170)
        self.edit.setStyleSheet("QDateEdit::drop-down {border:0;width:26px;}")
        raw = sub.get("expiry")
        self.original = raw
        if raw is not None:
            stamp, _, _ = describe_expiry(raw, datetime.now(), DEFAULT_DAYS)
            self.edit.setDate(QDate.fromString(stamp[:10], Qt.ISODate))
            source = {"header": "订阅提供", "verge": "Clash Verge", "node": "订阅节点信息"}.get(
                sub.get("expiry_source"), "手动记录")
            shell.fields.addWidget(label(f"{source}  ·  {stamp}", "value"))
        else:
            self.edit.setDate(QDate.currentDate())
        self.initial = self.edit.date()
        self.enabled.setChecked(raw is not None)
        self.edit.setEnabled(self.enabled.isChecked())
        self.enabled.toggled.connect(self.edit.setEnabled)
        if self.minimumWidth() < 400:
            shell.fields.addWidget(self.enabled)
            shell.fields.addWidget(self.edit)
        else:
            shell.fields.addLayout(row(self.enabled, None, self.edit))
        hint = "按本地日期记录。取消勾选并保存即可清空。"
        if sub["source"] == "url" or sub.get("verge_uid") or sub.get("expiry_source") == "node":
            hint += "手填日期优先，清空后下次刷新可重新读取订阅提供的时间。"
        note = label(hint, "sub")
        note.setWordWrap(True)
        shell.fields.addWidget(note)
        shell.actions(self, "保存")

    def submit(self):
        self.value = None
        if self.enabled.isChecked():
            self.value = self.edit.date().toString(Qt.ISODate)
            if self.original is not None and self.edit.date() == self.initial:
                self.value = self.original
        self.accept()


def edit_subscription(window, sid):
    def lookup(state):
        return next((s for s in state["subscriptions"] if s["id"] == sid), None)

    sub = lookup(window.state)
    if window.closing or not sub:
        return
    original = sub.get("expiry"), sub.get("expiry_source")
    dialog = SubscriptionDateDialog(window, sub)

    def apply(state):
        current = lookup(state)
        if not current or (current.get("expiry"), current.get("expiry_source")) != original:
            raise ValueError("此订阅已变更，请重新打开后核对。")
        if dialog.value is None:
            current.pop("expiry", None)
            current.pop("expiry_source", None)
        else:
            current.update(expiry=dialog.value, expiry_source="manual")

    try:
        if (dialog.exec() == QDialog.Accepted and not window.closing
                and dialog.value != original[0] and window.save(apply)):
            window.draw()
    finally:
        dialog.deleteLater()


class _SubscriptionButton(_Action):
    def __init__(self, window, sub):
        super().__init__()
        self.manager = window.reminders
        self.sid = sub["id"]
        self.setObjectName("subscriptionExpiry")
        self.setProperty("kind", "quiet")
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("编辑或清空订阅到期日期")
        self.clicked.connect(self.edit)
        self.manager.changed.connect(self.refresh)
        self.refresh()

    def edit(self):
        edit_subscription(self.manager.window, self.sid)

    def refresh(self):
        item = self.manager.by_subscription.get(self.sid)
        self.setText(f"{item.stamp}  ·  {item.status}" if item else "设置到期日期")
        stage = item.stage if item else "empty"
        if self.property("stage") == stage:
            return
        self.setProperty("stage", stage)
        color, tint = _COLORS.get(stage, _SOON)
        self.setIcon(icon("clock", color, 16))
        self.setStyleSheet(f"""
            QPushButton#subscriptionExpiry {{color:{color};background:{tint};padding:1px 9px;}}
            QPushButton#subscriptionExpiry:hover, QPushButton#subscriptionExpiry:focus {{border-color:{color};}}
            QPushButton#subscriptionExpiry:pressed {{background:white;}}
        """)


def subscription_expiry_button(window, sub):
    return _SubscriptionButton(window, sub)


class _ExpiryRow(_Action):
    def __init__(self, window, item, compact):
        super().__init__()
        self.manager = window.reminders
        if getattr(window, "discreet", False):
            item = replace(item, name=window.display_owner(item.owner, item.name, subscription=not item.product))
        self.item = item
        self.setObjectName("expiryRow")
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.setAutoDefault(False)
        service = PRODUCTS[item.product] + " 会员" if item.product else "Clash 订阅"
        self.caption = label()
        self.caption.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.caption.setStyleSheet("font-weight:600;color:#283753;")
        separator = "\n" if compact else "    ·    "
        self.detail = label(service + separator + item.stamp, "sub")
        self.detail.setStyleSheet("color:#596b87;")
        words = QVBoxLayout()
        words.setSpacing(3)
        words.addWidget(self.caption)
        words.addWidget(self.detail)
        status = label(item.status)
        fg, bg = _COLORS.get(item.stage, _SOON)
        status.setStyleSheet(f"color:{fg};background:{bg};padding:4px 9px;border-radius:8px;font-weight:600;")
        layout = row()
        layout.setContentsMargins(13, 10, 13, 10)
        layout.addLayout(words, 1)
        layout.addWidget(status, 0, Qt.AlignVCenter)
        arrow = icon_label("forward", "#7d8ead", 15)
        layout.addWidget(arrow, 0, Qt.AlignVCenter)
        for part in (self.caption, self.detail, status, arrow):
            part.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setLayout(layout)
        self.setStyleSheet("""
            QPushButton#expiryRow {background:#f5f7fb;border:1px solid #edf0f6;border-radius:11px;padding:0;min-height:66px;}
            QPushButton#expiryRow:hover {background:#eef2ff;border-color:#becbf2;}
            QPushButton#expiryRow:focus {border-color:#687ecc;}
            QPushButton#expiryRow:pressed {background:#e2e9ff;}
        """)
        if compact:
            self.setStyleSheet(self.styleSheet() + "QPushButton#expiryRow {min-height:90px;}")
        self.setAccessibleName(f"{item.name}，{service}，{item.stamp}，{item.status}，编辑时间")
        self.setToolTip("核对或更新到期时间")
        self.clicked.connect(self.edit)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.caption.setText(self.caption.fontMetrics().elidedText(
            self.item.name, Qt.ElideMiddle, self.caption.width()))

    def edit(self):
        if self.item.product:
            edit_card_times(self.manager.window, self.item.owner, self.item.product)
        else:
            edit_subscription(self.manager.window, self.item.owner)


class ReminderCenter(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.manager = window.reminders
        shell = self.shell = DialogShell(self, "到期提醒", "bell", width=570)
        self.enabled = Toggle("启用到期提醒")
        self.enabled.setObjectName("reminderEnabled")
        self.enabled.setChecked(self.manager.enabled)
        self.days = QSpinBox()
        self.days.setObjectName("reminderDays")
        self.days.setAccessibleName("提前提醒天数")
        self.days.setRange(0, 90)
        self.days.setButtonSymbols(QSpinBox.NoButtons)
        self.days.setSuffix(" 天")
        self.days.setValue(window.state.get("reminders", {}).get("days", DEFAULT_DAYS))
        self.days.setFixedWidth(70)
        self.days.setAlignment(Qt.AlignCenter)
        self.days.setEnabled(self.manager.enabled)
        self.enabled.toggled.connect(self.days.setEnabled)
        less, more = button("−", fn=self.days.stepDown), button("+", fn=self.days.stepUp)
        for step, title in ((less, "减少一天"), (more, "增加一天")):
            step.setFixedWidth(34)
            step.setStyleSheet("QPushButton {padding:0;font-size:17px;}")
            step.setAccessibleName(title)
            step.setAutoDefault(False)
            step.setEnabled(self.manager.enabled)
            self.enabled.toggled.connect(step.setEnabled)
        if self.minimumWidth() < 440:
            shell.fields.addLayout(row(label("启用提醒", "value"), None, self.enabled))
            shell.fields.addLayout(row(label("提前"), None, less, self.days, more))
        else:
            shell.fields.addLayout(row(label("启用提醒", "value"), self.enabled, None, label("提前"), less, self.days, more))
        delivery = ("运行时每天 8:00 至 22:00 最多通知一次。" if window.tray and QSystemTrayIcon.supportsMessages()
                    else "当前仅在应用内显示提醒。")
        hint = label(delivery + "到期时间以服务商为准。", "sub")
        hint.setWordWrap(True)
        shell.fields.addWidget(hint)
        self.rows = QVBoxLayout()
        self.rows.setSpacing(8)
        shell.fields.addLayout(self.rows)
        self.snapshot = None
        self.refresh()
        self.manager.changed.connect(self.refresh)
        shell.actions(self, "保存设置")
        self.days.setToolTip("按本地日期计算，0 天表示到期当天提醒")

    def refresh(self):
        records = self.manager.records
        if records == self.snapshot:
            return
        self.snapshot = records
        focused = self.focusWidget()
        while self.rows.count():
            widget = self.rows.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        if not records:
            self.rows.addWidget(form_section("暂无到期记录"))
            note = label("可在账号卡片中填写会员有效期，或在「网络配置 → Clash 订阅」中设置订阅到期日期。")
            note.setWordWrap(True)
            self.rows.addWidget(note)
        for title, stages in (("已到期", ("expired",)), ("即将到期", ("today", "soon")), ("其他记录", ("later",))):
            group = [x for x in records if x.stage in stages]
            if not group:
                continue
            self.rows.addWidget(form_section(f"{title}   {len(group)}"))
            for item in group:
                entry = _ExpiryRow(self.manager.window, item, self.minimumWidth() < 500)
                self.rows.addWidget(entry)
                if (isinstance(focused, _ExpiryRow) and item.owner == focused.item.owner
                        and item.product == focused.item.product):
                    entry.setFocus()
        self.shell.scroll.updateGeometry()

    def submit(self):
        def apply(state):
            state.setdefault("reminders", {}).update(enabled=self.enabled.isChecked(), days=self.days.value())

        if not self.manager.window.closing and self.manager.window.save(apply):
            self.accept()
            if self.manager.window.navindex == 7:
                self.manager.window.draw()
