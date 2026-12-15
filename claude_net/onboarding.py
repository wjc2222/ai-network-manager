"""Four-step account setup. Only the caller may commit an accepted draft."""
from threading import Thread
from pathlib import Path
from .catalog_rows import catalog_rows

from PySide6.QtCore import QEvent, QObject, Qt, Signal, Slot
from PySide6.QtWidgets import (QButtonGroup, QDialog, QFormLayout, QHBoxLayout,
                               QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from .dialogs import AccountForm, SubForm
from .model import ROUTE_LABELS, clean_label, uid
from .reminders import apply_subscription_expiry
from .subscription_stats import apply_subscription_stats
from .theme import button, icon_label, label


STEPS = ("账号信息", "选择线路", "填写资料", "确认配置")
ROUTES = {
    "subscription": ("layers", "只有订阅链接或 YAML 文件，直接使用订阅节点。"),
    "chain": ("route", "先连接订阅节点，再通过家宽代理使用固定出口。"),
    "residential": ("wifi", "能直接连上家宽代理，可根据家宽资料检测出口 IP。"),
}
STYLE = """
QLabel#setupStep {border:1px solid #dfe4ef;border-radius:9px;background:#fafbff;color:#596683;padding:7px 2px;}
QLabel#setupStep[complete="true"] {color:#176d62;border-color:#cce9e1;background:#e6f7f1;}
QLabel#setupStep[current="true"] {background:#5155cb;border-color:#454dc5;color:white;font-weight:600;}
QFrame#dialogSurface QLabel#setupHeading {font-size:18px;font-weight:650;color:#1c3056;}
QFrame#dialogSurface QLabel#setupNote {color:#516688;background:#f2f6ff;
    border-radius:8px;padding:12px 14px;}
QDialog#managerDialog QPushButton#routeCard {padding:0;border:2px solid #dae2f1;border-radius:12px;}
QDialog#managerDialog QPushButton#routeCard:checked {background:#f1f5ff;border-color:#6d80ec;}
QDialog#managerDialog QPushButton#routeCard:enabled:hover {background:#f7f9ff;border-color:#a4b4ee;}
QDialog#managerDialog QPushButton#routeCard:enabled:checked:hover {background:#e6edff;border-color:#576ece;}
QDialog#managerDialog QPushButton#routeCard:enabled:pressed,
QDialog#managerDialog QPushButton#routeCard:enabled:checked:pressed {background:#d9e3ff;border-color:#4459b9;}
QDialog#managerDialog QPushButton#routeCard:enabled:focus,
QDialog#managerDialog QPushButton#routeCard:enabled:checked:focus {border-color:#374fca;}
QPushButton#routeCard QLabel#routeTitle {font-size:16px;font-weight:600;color:#273956;}
QPushButton#routeCard QLabel#routeTick {color:#465eda;font-size:18px;font-weight:700;}
"""


def _wrapped(text, name="dialogHint"):
    field = label(text)
    field.setObjectName(name)
    field.setWordWrap(True)
    field.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    return field


class _Import(QObject):
    """The worker owns no QWidget references and never writes to the store."""
    finished = Signal(object, str)

    def run(self, load, name, source, value, direct):
        metadata = {}
        try:
            nodes, skipped = load(source, value, direct=direct, metadata=metadata)
            sub = dict(id=uid(), name=name, source=source, value=value,
                       nodes=nodes, skipped=skipped)
            if "catalog" in metadata:
                sub["catalog"] = metadata["catalog"]
            apply_subscription_expiry(sub, metadata)
            apply_subscription_stats(sub, metadata)
        except Exception:
            # OS and parser exceptions may contain file names or credentials.
            hint = ("请检查 HTTPS 链接和下载方式，或改用本地 YAML。" if source == "url"
                    else "请检查文件是否可读、大小不超过 4 MiB 且含有支持的节点。")
            self.finished.emit(None, "导入失败。" + hint)
        else:
            self.finished.emit(sub, "")


class SetupWizard(AccountForm):
    def __init__(self, parent, state):
        self.step = 0
        self.launch_after = False
        self.imported_subscriptions = []
        self._drafts = []
        self._route_drafts = {}
        self._accounts = state.get("accounts", ())
        self._job = self._source_form = None
        self._closed = False
        super().__init__(parent, dict(state, subscriptions=list(state.get("subscriptions", ()))),
                         title="添加账号")
        self._show_step(0)

    def setup_controls(self):
        self.setStyleSheet(self.styleSheet() + STYLE)
        available = self.screen().availableGeometry()
        compact = available.width() < 545
        self.resize(min(622, available.width() - 32), min(454, available.height() - 62))
        if compact:
            self.shell.outer.setContentsMargins(12, 12, 12, 12)
            self.shell.outer.setSpacing(10)
            self.form.setRowWrapPolicy(QFormLayout.WrapAllRows)
            self.front.setMinimumWidth(145)
            self.setStyleSheet(self.styleSheet() + """
                QDialog#managerDialog QPushButton {padding:1px 5px;}
                QDialog#managerDialog QPushButton[kind="primary"] {padding:1px 6px;}
            """)
        self.form.setVerticalSpacing(14)
        self.form.labelForField(self.target).setText("默认入口")
        self.form.labelForField(self.ip_row).setText("固定出口 IP")
        self.shell.fields.setContentsMargins(22, 20, 22, 20)
        self.shell.fields.setSpacing(16)
        self.shell.fields.setAlignment(Qt.AlignTop)
        self.help_button = button("图文帮助", "quiet", self._help)
        self.home_help = button("家宽帮助", "quiet", lambda: self.open_guide("residential"))
        self.shell.outer.itemAt(0).layout().addWidget(self.help_button)
        self.shell.outer.itemAt(0).layout().addWidget(self.home_help)
        self.progress = []
        strip = QHBoxLayout()
        for i, text in enumerate(STEPS):
            chip = label(text if compact else f"{i + 1}   {text}")
            chip.setObjectName("setupStep")
            chip.setAlignment(Qt.AlignCenter)
            self.progress.append(chip)
            strip.addWidget(chip, 1)
        self.shell.outer.insertLayout(1, strip)
        self.heading = _wrapped("", "setupHeading")
        self.shell.fields.insertWidget(0, self.heading)
        self.cards = QButtonGroup(self)
        self.route_cards = {}
        for mode, (glyph, tip) in ROUTES.items():
            tile = self._route_card(mode, glyph, tip)
            self.cards.addButton(tile, self.route.findData(mode))
            self.route_cards[mode] = tile
            self.form.addRow(tile)
        self.cards.idClicked.connect(self.route.setCurrentIndex)
        if not self.subs:
            self.route.setCurrentIndex(self.route.findData("subscription"))
        self.import_button = button("导入订阅", fn=self.import_subscription, ic="download")
        self.import_info = _wrapped("")
        imports = self.imports = QWidget()
        tools = QHBoxLayout(imports)
        tools.setContentsMargins(0, 0, 0, 0)
        tools.setSpacing(12)
        tools.addWidget(self.import_info, 1)
        tools.addWidget(self.import_button)
        self.form.insertRow(self.form.getWidgetPosition(self.sub)[0], imports)
        self.review = QWidget()
        self.review_rows = QFormLayout(self.review)
        self.review_rows.setContentsMargins(0, 0, 0, 0)
        self.review_rows.setHorizontalSpacing(24)
        self.review_rows.setVerticalSpacing(12)
        self.review_rows.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.form.addRow(self.review)
        self.note = _wrapped("", "setupNote")
        self.shell.fields.addWidget(self.note)
        self.shell.fields.addStretch()
        self.back = button("上一步", fn=self.previous_step, ic=None if compact else "back")
        self.save_only = button("仅保存", fn=lambda: self.finish(False))
        self.advance = button("下一步", "primary", self.next_step)
        self.advance.setMinimumWidth(106)
        footer = QHBoxLayout()
        footer.setSpacing(10)
        footer.addWidget(button("取消", "quiet", self.reject))
        footer.addStretch()
        for item in (self.back, self.save_only, self.advance):
            item.setMinimumHeight(36)
            footer.addWidget(item)
        self.shell.outer.addLayout(footer)
        for auxiliary in self.findChildren(QPushButton):
            auxiliary.setAutoDefault(False)
            auxiliary.installEventFilter(self)
        self.advance.setDefault(True)

    def eventFilter(self, watched, event):
        # A default QPushButton can consume Return before QDialog sees it.
        if (event.type() == QEvent.KeyPress and isinstance(watched, QPushButton)
                and event.key() in (Qt.Key_Return, Qt.Key_Enter)):
            self._activate_enter(event, watched)
            return True
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self._activate_enter(event, self.focusWidget())
            return
        super().keyPressEvent(event)

    def _activate_enter(self, event, target):
        # A held key must not advance again after the current step changes.
        event.accept()
        if self._closed or event.isAutoRepeat() or event.modifiers() not in (Qt.NoModifier, Qt.KeypadModifier):
            return
        if isinstance(target, QPushButton):
            target.click()
        elif self.step < 3:
            self.advance.click()

    def _route_card(self, mode, glyph, tip):
        tile = button("")
        tile.setObjectName("routeCard")
        tile.setCheckable(True)
        tile.setAccessibleName(ROUTE_LABELS[mode])
        tile.setAccessibleDescription(tip)
        tile.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        row = QHBoxLayout(tile)
        row.setContentsMargins(16, 12, 16, 12)
        row.setSpacing(14)
        ink, tint = {"subscription": ("#4654cb", "#e8edff"), "chain": ("#6b46af", "#f0eaff"),
                     "residential": ("#117e72", "#def6ef")}[mode]
        mark = icon_label(glyph, ink, 22)
        mark.setFixedSize(38, 38)
        mark.setAlignment(Qt.AlignCenter)
        mark.setStyleSheet(f"border-radius:11px;background:{tint};")
        row.addWidget(mark)
        text = QVBoxLayout()
        text.setSpacing(4)
        title = label(ROUTE_LABELS[mode])
        title.setObjectName("routeTitle")
        text.addWidget(title)
        text.addWidget(_wrapped(tip))
        row.addLayout(text, 1)
        tick = label()
        tick.setObjectName("routeTick")
        tick.setFixedWidth(20)
        tile.toggled.connect(lambda on: tick.setText("✓" if on else ""))
        row.addWidget(tick)
        for child in tile.findChildren(QWidget):
            child.setAttribute(Qt.WA_TransparentForMouseEvents)
        return tile

    def _help(self):
        key = ("account", "routes", "residential" if self.route.currentData() == "residential"
               else "subscription", "start")[self.step]
        self.open_guide(key)

    def _show_step(self, step):
        self.step = step
        self.error.hide()
        for i, chip in enumerate(self.progress):
            chip.setProperty("complete", i < step)
            chip.setProperty("current", i == step)
            chip.style().unpolish(chip)
            chip.style().polish(chip)
        self.back.setVisible(step > 0)
        chain = step == 2 and self.route.currentData() == "chain"
        self.home_help.setVisible(chain)
        self.help_button.setText("订阅帮助" if chain else "图文帮助")
        self.save_only.setVisible(step == 3)
        self.advance.setText(("下一步", "下一步", "核对配置", "保存并验证后打开")[step])
        for item in (self.name, self.target):
            self.form.setRowVisible(item, step == 0)
        for item in (self.section, self.route):
            self.form.setRowVisible(item, False)
        for item in self.route_cards.values():
            self.form.setRowVisible(item, step == 1)
        self.form.setRowVisible(self.review, step == 3)
        self.heading.setText(("给账号起个名字", "你有哪些线路资料？",
                              ROUTE_LABELS[self.route.currentData()], "核对账号和线路")[step])
        self.note.setVisible(step != 1)
        self.note.setText(("名称仅在本机显示，方便区分多个账号。默认入口可以随时更改。",
                           "", "", "出口验证通过后才会打开所选入口。选择「仅保存」可稍后连接。")[step])
        self.show_route_fields(self.route.currentData())
        self._fit_height()
        self.shell.scroll.verticalScrollBar().setValue(0)
        detail = self.kind if self.route.currentData() == "residential" else (
            self.sub if self.subs else self.import_button)
        (self.name, self.cards.checkedButton(), detail, self.advance)[step].setFocus()

    def _fit_height(self):
        bounds = self.screen().availableGeometry()
        desired = self.shell.surface.heightForWidth(self.width() - 44) + 206
        height = min(max(448, desired), bounds.height() - 62)
        center = self.geometry().center().y()
        self.resize(self.width(), height)
        if self.isVisible():
            y = max(bounds.top() + 34, min(center - height // 2, bounds.bottom() - height - 12))
            self.move(self.x(), y - (self.geometry().y() - self.frameGeometry().y()))

    def route_changed(self, *_):
        # Keep a subscription exit separate from a chain's front node and home IP.
        old = self._previous_route
        if old in ("subscription", "chain"):
            index = self.front.currentIndex()
            self._route_drafts[old] = dict(sub=self.sub.currentData(), front=self.front.currentData(),
                                           front_alias=self._node_names[index] if index >= 0 else "",
                                           ip=self.ip.text())
        super().route_changed()
        mode = self.route.currentData()
        draft = self._route_drafts.get(mode)
        if draft and draft["sub"]:
            self.sub.setCurrentIndex(self.sub.findData(draft["sub"]))
            self.nodes(binding=draft)
            if mode == "subscription":
                self.ip.setText(draft["ip"])

    def show_route_fields(self, mode):
        self.route_cards[mode].setChecked(True)
        detail = self.step == 2
        needs_sub = detail and mode != "residential"
        self.form.setRowVisible(self.imports, needs_sub)
        for item in (self.sub, self.front):
            self.form.setRowVisible(item, needs_sub and bool(self.subs))
        for item in self._home_rows:
            self.form.setRowVisible(item, detail and mode != "subscription")
        self.form.setRowVisible(self.ip_row, detail)
        if needs_sub and not self._job:
            self.import_info.setText(("隐私模式已隐藏节点原名。" if self.discreet else "点击节点旁的眼睛可切换原名显示。") if self.subs
                                     else "先从链接、Clash Verge 或本地 YAML 导入。")
        if detail:
            self.note.setText("出口 IP 留空时只锁定本次连接。重新连接后，出口可能改变。" if mode == "subscription"
                              else "未提供出口 IP 时，填好家宽资料后点击「检测出口」。也可手动填写固定公网 IPv4，出口可能与入口不同。")
        self.shell.scroll.updateGeometry()

    def previous_step(self):
        if self.step and not self._job and not self.discovery_pending():
            self._preview = None
            self._show_step(self.step - 1)

    def next_step(self):
        if self._job or self._closed or self.discovery_pending():
            return
        try:
            if self.step == 0:
                name = clean_label(self.name.text())
                if any(a.get("name") == name for a in self._accounts):
                    raise ValueError("该账号名称已使用，请换一个名称。")
                if not self.target.currentData():
                    raise ValueError("请选择默认入口。")
            elif self.step == 2:
                if self.route.currentData() != "residential" and not self.sub.currentData():
                    raise ValueError("请点击「导入订阅」添加可用的节点。")
                self._preview = self.build_account()
                self._review(self._preview)
            elif self.step == 3:
                self.finish(True)
                return
        except ValueError as exc:
            self.fail(exc)
            return
        self._show_step(self.step + 1)

    def _review(self, account):
        rows = self.review_rows
        while rows.rowCount():
            rows.removeRow(0)
        rows.addRow("账号名称", _wrapped(account["name"]))
        rows.addRow("默认入口", _wrapped(self.target.currentText()))
        rows.addRow("线路模式", _wrapped(self.route.currentText()))
        if account["sub"]:
            rows.addRow("订阅", _wrapped(self.sub.currentText()))
            rows.addRow(self.front_eye.text(), _wrapped(self.front.currentText()))
        if account["residential"]:
            rows.addRow("家宽协议", _wrapped(self.kind.currentText()))
        expected = account["expected"]
        if expected and self._mask_ip:
            expected = "已指定（已隐藏）"
        rows.addRow("固定出口 IP", _wrapped(expected or "连接时自动锁定"))
        if self._drafts:
            rows.addRow("新增订阅", _wrapped(f"保存时一并添加 {len(self._drafts)} 个订阅"))

    def submit(self):
        self.next_step()

    def finish(self, launch):
        if self.step != 3 or self._job or self._closed:
            return
        self.value = self.result_data = self._preview
        self.imported_subscriptions = self._drafts
        self.launch_after = launch
        self.accept()

    def done(self, result):
        if not self.discovery_pending():
            self._closed = True
        super().done(result)

    def detect_exit(self):
        if self.step == 2 and not self._job and not self._closed:
            super().detect_exit()

    def import_subscription(self):
        if self._job or self._closed or self.step != 2 or self.discovery_pending():
            return
        if self._source_form is None:
            self._source_form = SubForm(self)
        form = self._source_form
        form.direct.setChecked(False)
        if form.exec() != QDialog.Accepted:
            return
        # Imported lazily because MainWindow owns the shared loader.
        from .window import load_nodes
        self.error.hide()
        self.import_info.setText("正在读取并检查节点…")
        for item in (self.import_button, self.back, self.advance, self.sub, self.front, self.front_eye, self.detect):
            item.setEnabled(False)
        self._job = _Import()
        self._job.finished.connect(self._loaded, Qt.QueuedConnection)
        Thread(target=self._job.run, args=(load_nodes, *form.result_data, form.direct.isChecked()),
               daemon=True).start()

    @Slot(object, str)
    def _loaded(self, sub, message):
        self._job = None
        if self._closed:
            return
        for item in (self.import_button, self.back, self.advance, self.sub, self.front, self.front_eye, self.detect):
            item.setEnabled(True)
        self.show_route_fields(self.route.currentData())
        if message:
            self.update_node_eye()
            self.fail(message)
            return
        self._source_form.deleteLater()
        self._source_form = None
        prior = next((s for s in self.subs if sub.get("source") == s.get("source") == "file"
                      and sub.get("value") and s.get("value") and Path(sub["value"]) == Path(s["value"])), None)
        if prior:
            sub = prior
        else:
            self._drafts.append(sub)
            self.subs.append(sub)
        self.refresh_subscriptions(sub["id"])
        self.nodes()
        self.show_route_fields(self.route.currentData())
        hint = "隐私模式已隐藏节点原名。" if self.discreet else "点击眼睛可切换原名显示。"
        self.import_info.setText(f"已载入 {len(catalog_rows(sub))} 个节点。" + hint)
        self._fit_height()
        self.front.setFocus()
