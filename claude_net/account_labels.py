"""Account tags are local metadata. A group exists while an account uses it."""
from collections import Counter
from html import escape
from unicodedata import normalize
from zlib import crc32

from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QHBoxLayout, QLayout, QLineEdit, QListWidget,
    QListWidgetItem, QMenu, QPushButton, QSizePolicy, QStyle, QStyleOptionButton, QWidget,
)

from .dialog_shell import DialogShell
from .theme import button, from_svg, label


MAX_TAGS = 8
MAX_LENGTH = 20
_COLORS = ("#6779bd", "#688597", "#8e81b9", "#518ba3", "#7983ad", "#4d948c")


def _name(text):
    if not isinstance(text, str):
        return ""
    name = normalize("NFC", " ".join(text.split()))
    return name if len(name) <= MAX_LENGTH and name.isprintable() else ""


def clean_tags(raw):
    """Ignore malformed entries and keep the first spelling and insertion order."""
    result = {}
    if isinstance(raw, (list, tuple)):
        for item in raw:
            name = _name(item)
            if name:
                result.setdefault(name.casefold(), name)
                if len(result) == MAX_TAGS:
                    break
    return list(result.values())


def matches_tag(account, tag_filter):
    if tag_filter == "":
        return True
    tags = clean_tags(account.get("tags"))
    return not tags if tag_filter is None else tag_filter.casefold() in (tag.casefold() for tag in tags)


def _groups(accounts):
    names, counts = {}, Counter()
    for account in accounts:
        for tag in clean_tags(account.get("tags")):
            counts[names.setdefault(tag.casefold(), tag)] += 1
    return counts


def _dot(tag):
    color = _COLORS[crc32(tag.casefold().encode()) % len(_COLORS)]
    return from_svg(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 12 12">'
                    f'<circle cx="6" cy="6" r="4.3" fill="{color}"/></svg>', 12)


_STYLE = """
QPushButton#tagFilter, QPushButton#tagManage, QPushButton#tagMore, QPushButton#tagChip {
    min-height:0; padding:0 10px; color:#576378; border:1px solid #d2ddef;
    border-radius:7px; background:#fff; font-weight:500; font-size:13px;}
QPushButton#tagChip {background:#f6f8fc; padding:0 7px; color:#49576d; font-size:12px;}
QPushButton#tagChip[empty="true"] {color:#5d6d8a; border:1px dashed #b5c5e1;}
QPushButton#tagManage {color:#556379; padding:0 6px; font-size:12px;}
QPushButton#tagMore {padding:0 7px;}
QPushButton#tagMore::menu-indicator {image:none;width:0;}
QPushButton#tagFilter:hover, QPushButton#tagChip:hover, QPushButton#tagMore:hover,
QPushButton#tagManage:hover {background:#edf1ff; border-color:#adbeea; color:#4d60b5;}
QPushButton#tagFilter:checked {background:#e5eafa; border-color:#b0c1f2; color:#3f54b3; font-weight:600;}
QPushButton#tagFilter:pressed, QPushButton#tagChip:pressed, QPushButton#tagMore:pressed,
QPushButton#tagManage:pressed {background:#dce4ff;}
QPushButton#tagFilter:focus, QPushButton#tagChip:focus, QPushButton#tagMore:focus,
QPushButton#tagManage:focus {border-color:#526bc5;}
QPushButton#tagFilter:disabled, QPushButton#tagChip:disabled, QPushButton#tagMore:disabled,
QPushButton#tagManage:disabled {background:#f1f3f8; color:#818da3; border-color:#dce2ed;}
"""


def _row(widget, name, height):
    widget.setObjectName(name)
    widget.setStyleSheet(_STYLE)
    widget.setFixedHeight(height)
    widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    layout = QHBoxLayout(widget)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(6)
    return layout


class _Pill(QPushButton):
    def __init__(self, text, tag="", suffix="", *, chip=False):
        super().__init__()
        self.caption, self.suffix = text, suffix
        self.setObjectName("tagChip" if chip else "tagFilter")
        self.setAccessibleName(text + suffix)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(24 if chip else 30)
        self.setText(text.replace("&", "&&") + suffix)
        if tag:
            self.setIcon(_dot(tag))
            self.setIconSize(QSize(12, 12))
            self.setToolTip("<qt>" + escape(text) + "</qt>")
        self.setMaximumWidth(124 if chip else 180)
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)

    def minimumSizeHint(self):
        minimum = 66 if self.objectName() == "tagChip" else 48
        return QSize(min(self.sizeHint().width(), minimum), self.height())

    def _padding(self):
        margin = 18 if self.objectName() == "tagChip" else 24
        if not self.icon().isNull():
            margin += self.iconSize().width() + 4
        return margin

    def sizeHint(self):
        self.ensurePolished()
        # Qt rounds horizontalAdvance, while elidedText uses fractional glyph widths.
        return QSize(self._padding() + self.fontMetrics().horizontalAdvance(self.caption + self.suffix) + 1,
                     self.height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        metrics = self.fontMetrics()
        width = self.width() - self._padding() - metrics.horizontalAdvance(self.suffix)
        text = metrics.elidedText(self.caption, Qt.ElideRight, max(0, width))
        self.setText(text.replace("&", "&&") + self.suffix)


class TagChips(QWidget):
    def __init__(self, window, owner):
        super().__init__()
        row = _row(self, "accountTagChips", 24)
        account = next(a for a in window.state["accounts"] if a["id"] == owner)
        tags = clean_tags(account.get("tags"))
        pills = [_Pill(tag, tag, chip=True) for tag in tags[:2]]
        if len(tags) > 2:
            pills.append(_Pill(f"+{len(tags) - 2}", chip=True))
        if not pills:
            add = _Pill("＋ 添加标签", chip=True)
            add.setProperty("empty", True)
            pills.append(add)
        for pill in pills:
            pill.setToolTip("<qt>编辑标签" + ("<br>" + escape(" · ".join(tags)) if tags else "") + "</qt>")
            pill.setAccessibleName(f'{account["name"]}，编辑标签，{pill.accessibleName()}')
            pill.clicked.connect(lambda: edit_tags(window, owner))
            row.addWidget(pill)
        row.addStretch()


class TagStrip(QWidget):
    """The selected filter stays visible when other groups move into the menu."""
    def __init__(self, window, callback):
        super().__init__()
        self.manager, self.callback = window, callback
        row = _row(self, "accountTagStrip", 36)
        row.setSizeConstraint(QLayout.SetNoConstraint)
        accounts = window.state["accounts"]
        groups = _groups(accounts)
        self.filters = {}
        ungrouped = sum(matches_tag(a, None) for a in accounts)
        for key, name, count in [("", "全部", len(accounts)), (None, "未分组", ungrouped),
                                 *((tag, tag, n) for tag, n in groups.items())]:
            pill = _Pill(name, key, f"  {count}")
            pill.setCheckable(True)
            pill.clicked.connect(lambda _, value=key: self.select(value))
            self.filters[key] = pill
            row.addWidget(pill)
        self.more = button("更多", ic="more")
        self.more.setObjectName("tagMore")
        self.more.setFixedHeight(32)
        self.menu = QMenu(self.more)
        self.menu.aboutToShow.connect(self._fill_menu)
        self.more.setMenu(self.menu)
        row.addWidget(self.more)
        row.addStretch()
        self.manage = button("管理标签", fn=lambda: manage_tags(window), ic="tag")
        self.manage.setObjectName("tagManage")
        self.manage.setAccessibleName("管理标签")
        self.manage.setToolTip("管理标签")
        self.manage.setFixedHeight(32)
        row.addWidget(self.manage)
        self.select(getattr(window, "account_tag_filter", ""), notify=False)

    def select(self, key, *, notify=True):
        if key not in self.filters:
            key = next((k for k in self.filters if k and k.casefold() == key.casefold()), "")
        self.manager.account_tag_filter = key
        for value, pill in self.filters.items():
            pill.setChecked(value == key)
        self._fit()
        if notify:
            self.callback()

    def _fit(self):
        spacing = self.layout().spacing()
        self.manage.setText("管理标签" if self.width() >= 340 else "")
        budget = self.width() - self.manage.sizeHint().width() - spacing
        widths = {k: min(p.sizeHint().width(), p.maximumWidth()) + spacing for k, p in self.filters.items()}
        overflow = sum(widths.values()) > budget
        self.more.setVisible(overflow)
        if overflow:
            budget -= self.more.sizeHint().width() + spacing
        selected = self.manager.account_tag_filter
        for key in sorted(self.filters, key=lambda k: k != selected):
            show = key == selected or widths[key] <= budget
            self.filters[key].setVisible(show)
            if show:
                budget -= widths[key]

    def minimumSizeHint(self):
        # The current number of visible pills must not constrain the next resize.
        return QSize(240, 36)

    def _fill_menu(self):
        self.menu.clear()
        for key, pill in self.filters.items():
            if pill.isHidden():
                action = self.menu.addAction(pill.icon(), pill.accessibleName().replace("&", "&&"))
                action.triggered.connect(lambda _, value=key: self.select(value))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()


_DIALOG_STYLE = """
QCheckBox {spacing:10px; padding:6px 9px; color:#364560; border-radius:8px;}
QCheckBox::indicator {width:16px; height:16px; background:transparent; border:none; image:none;}
QCheckBox:hover {background:#f3f5fa;}
QCheckBox:checked {background:#e8edff; color:#2e3b5c;}
QCheckBox:pressed {background:#dce6ff;}
QCheckBox:disabled {background:#f4f6fa; color:#929db2;}
QListWidget {padding:4px; border-color:#e0e5f0; outline:none;}
QListWidget:focus {border-color:#7689cf;}
QListWidget::item {padding:8px; border-radius:8px; color:#364560;}
QListWidget::item:hover {background:#f3f5fa;}
QListWidget::item:selected {background:#e8edff; color:#2e3b5c;}
QPushButton#tagDelete:enabled {color:#ae4744; border-color:#e9c5c1;}
QPushButton#tagDelete:enabled:hover {background:#fef2f0; border-color:#dc9991;}
QPushButton#tagDelete:enabled:pressed {background:#f8dfdc;}
QPushButton#tagDelete:enabled:focus {border-color:#bc5149;}
"""


class _Check(QCheckBox):
    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        # Keep Qt's label, focus, and accessibility. Only the indicator is custom.
        super().paintEvent(event)
        option = QStyleOptionButton()
        self.initStyleOption(option)
        indicator = self.style().subElementRect(QStyle.SE_CheckBoxIndicator, option, self)
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.translate(indicator.topLeft())
            painter.scale(indicator.width() / 16, indicator.height() / 16)
            if self.isChecked():
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor("#40529f" if self.isDown() else "#4d60b5"))
                painter.drawRoundedRect(QRectF(0, 0, 16, 16), 4, 4)
                tick = QPainterPath()
                tick.moveTo(4, 8)
                tick.lineTo(7, 11)
                tick.lineTo(12, 5.5)
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QPen(Qt.white, 1.9, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                painter.drawPath(tick)
            else:
                edge = "#8394cc" if self.underMouse() or self.hasFocus() else "#bcc7dc"
                painter.setPen(QPen(QColor(edge if self.isEnabled() else "#dce2ef"), 1.25))
                painter.setBrush(QColor("#ffffff" if self.isEnabled() else "#f3f5fa"))
                painter.drawRoundedRect(QRectF(.7, .7, 14.6, 14.6), 3.5, 3.5)


class _TagDialog(QDialog):
    def __init__(self, window, title):
        super().__init__(window)
        self.manager = window
        self.shell = DialogShell(self, title, "tag", width=460)
        self.setStyleSheet(self.styleSheet() + _DIALOG_STYLE)
        self.groups = _groups(window.state["accounts"])
        self.entry = QLineEdit()
        self.entry.setObjectName("tagEntry")
        self.entry.setClearButtonEnabled(True)
        self.entry.textChanged.connect(self.shell.error.hide)

    def error(self, message):
        self.shell.error.setText(message)
        self.shell.error.show()
        self.entry.setFocus()
        self.entry.selectAll()

    def name(self):
        name = _name(self.entry.text())
        if not name:
            self.error(f"请输入 1 至 {MAX_LENGTH} 个可见字符。")
        return name


class TagEditor(_TagDialog):
    def __init__(self, window, account):
        super().__init__(window, "编辑标签")
        self.owner = account["id"]
        self.shell.add_owner(window.display_owner(account["id"], account["name"]) if getattr(window, "discreet", False) else account["name"])
        line = QHBoxLayout()
        self.entry.setPlaceholderText(f"输入新标签，最多 {MAX_LENGTH} 个字符")
        self.entry.setAccessibleName("新标签")
        self.entry.returnPressed.connect(self.add_tag)
        line.addWidget(self.entry, 1)
        line.addWidget(button("添加", fn=self.add_tag, ic="add"))
        self.shell.outer.insertLayout(1, line)
        self.counter = label("", "sub")
        self.shell.outer.insertWidget(2, self.counter)
        self.shell.fields.setSpacing(5)
        self.shell.scroll.setMaximumHeight(max(140, min(340, self.screen().availableGeometry().height() - 320)))
        self.checks = {}
        self.empty = label("还没有标签，输入名称后按回车添加。", "sub")
        self.shell.fields.addWidget(self.empty)
        self.empty.setVisible(not self.groups)
        for name in [*clean_tags(account.get("tags")), *self.groups]:
            if name.casefold() not in self.checks:
                self._append(name, matches_tag(account, name))
        self.shell.fields.addStretch()
        self._count()
        self.shell.actions(self, "保存")
        # Enter in the entry creates a new choice without submitting the dialog.
        for action in self.findChildren(QPushButton):
            action.setDefault(False)
        self.entry.setFocus()

    def _append(self, name, checked):
        check = _Check(name.replace("&", "&&"))
        check.setAccessibleName(name)
        check.setToolTip("<qt>" + escape(name) + "</qt>")
        check.setIcon(_dot(name))
        check.setIconSize(QSize(12, 12))
        check.setCursor(Qt.PointingHandCursor)
        check.setChecked(checked)
        check.toggled.connect(self._count)
        self.checks[name.casefold()] = check
        self.shell.fields.insertWidget(len(self.checks), check)
        return check

    def _count(self):
        count = sum(c.isChecked() for c in self.checks.values())
        self.counter.setText(f"已选 {count} / {MAX_TAGS}     可同时加入多个分组")
        for check in self.checks.values():
            check.setEnabled(count < MAX_TAGS or check.isChecked())
        self.shell.error.hide()

    def add_tag(self):
        name = self.name()
        if not name:
            return False
        check = self.checks.get(name.casefold())
        if not (check and check.isChecked()) and sum(c.isChecked() for c in self.checks.values()) >= MAX_TAGS:
            self.error(f"每个账号最多选择 {MAX_TAGS} 个标签，请先取消一个。")
            return False
        self.empty.hide()
        if check is None:
            check = self._append(name, False)
        check.setChecked(True)
        self.entry.clear()
        self.entry.setFocus()
        QTimer.singleShot(0, self, lambda: self._reveal(check))
        return True

    def _reveal(self, check):
        desired = min(self.shell.scroll.maximumHeight(), self.shell.surface.sizeHint().height() + 2)
        if self.shell.scroll.height() < desired:
            self.resize(self.width(), self.height() + desired - self.shell.scroll.height())
        self.shell.scroll.ensureWidgetVisible(check, 0, 6)

    def submit(self):
        if self.entry.text().strip() and not self.add_tag():
            return
        tags = [c.accessibleName() for c in self.checks.values() if c.isChecked()]

        def apply(state):
            account = next((a for a in state["accounts"] if a["id"] == self.owner), None)
            if account is None:
                raise ValueError("账号已移除。")
            account["tags"] = tags

        if self.manager.save(apply):
            self.accept()


class TagManager(_TagDialog):
    def __init__(self, window):
        super().__init__(window, "管理标签")
        self.shell.add_owner(f"共 {len(self.groups)} 个标签")
        if self.groups:
            self.listing = QListWidget()
            self.listing.setObjectName("tagList")
            self.listing.setAccessibleName("选择要管理的标签")
            self.listing.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self.listing.setIconSize(QSize(12, 12))
            self.listing.setFixedHeight(min(240, 40 * len(self.groups) + 12))
            for name, count in self.groups.items():
                item = QListWidgetItem(_dot(name), f"{name}    ·    {count} 个账号")
                item.setData(Qt.UserRole, name)
                item.setToolTip("<qt>" + escape(name) + "</qt>")
                self.listing.addItem(item)
            self.shell.fields.addWidget(self.listing)
            self.shell.fields.addWidget(label("标签名称", "sub"))
            self.entry.setAccessibleName("标签名称")
            self.entry.returnPressed.connect(self.rename)
            self.shell.fields.addWidget(self.entry)
            self.listing.currentItemChanged.connect(lambda item: self.entry.setText(item.data(Qt.UserRole)))
            self.listing.setCurrentRow(0)
        else:
            self.shell.fields.addWidget(label("还没有标签。点击账号卡片上的「添加标签」开始分组。", "sub"))
        line = QHBoxLayout()
        if self.groups:
            remove = button("删除标签", "quiet", self.remove)
            remove.setObjectName("tagDelete")
            line.addWidget(remove)
        line.addStretch()
        line.addWidget(button("关闭", fn=self.reject))
        if self.groups:
            line.addWidget(button("重命名", "primary", self.rename))
        self.shell.outer.addLayout(line)
        for action in self.findChildren(QPushButton):
            action.setAutoDefault(False)

    def rename(self):
        new = self.name()
        if not new:
            return
        current = self.listing.currentItem().data(Qt.UserRole)
        if new == current:
            self.error("请输入新的标签名称。")
        elif any(t != current and t.casefold() == new.casefold() for t in self.groups):
            self.error("标签名称已存在。")
        else:
            self._change(current, new)

    def remove(self):
        self._change(self.listing.currentItem().data(Qt.UserRole), "")

    def _change(self, current, new):
        action = f"将「{current}」重命名为「{new}」" if new else f"删除「{current}」"
        prompt = f"<qt>确定{escape(action)}？<br>这将更新 {self.groups[current]} 个账号的标签，账号和线路均会保留。</qt>"
        if not self.manager.ask(prompt):
            return

        def apply(state):
            for account in state["accounts"]:
                if matches_tag(account, current):
                    account["tags"] = clean_tags([
                        new if tag.casefold() == current.casefold() else tag
                        for tag in clean_tags(account["tags"])
                    ])

        if self.manager.save(apply):
            if (getattr(self.manager, "account_tag_filter", "") or "").casefold() == current.casefold():
                self.manager.account_tag_filter = new
            self.accept()


def _open(window, dialog):
    try:
        if dialog.exec() == QDialog.Accepted:
            window.draw()
    finally:
        dialog.deleteLater()


def edit_tags(window, owner):
    account = next((a for a in window.state["accounts"] if a["id"] == owner), None)
    if account and not getattr(window, "closing", False):
        _open(window, TagEditor(window, account))


def manage_tags(window):
    if not getattr(window, "closing", False):
        _open(window, TagManager(window))
