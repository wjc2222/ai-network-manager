"""Searchable account directory and responsive card grid."""
from collections import Counter

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget, QPushButton

from .account_labels import TagStrip, matches_tag
from .account_tile import AccountTile
from .entitlements import PRODUCTS, product_for
from .model import ROUTE_LABELS
from .theme import Choice, button, icon_label, label, search_box


_STYLE = """
QLabel#directoryTitle {color:#192238; font-size:24px; font-weight:700;}
QLabel#directoryCount {color:#4956be; background:#e7eaff; border-radius:10px; padding:2px 8px; font-size:14px; font-weight:600;}
QPushButton#directoryAdd {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #5967df,stop:1 #454fc5);
    border:1px solid #3d49bc; color:white; border-radius:10px; padding:1px 14px; font-size:14px; font-weight:600;}
QPushButton#directoryAdd:hover {background:#3846bf;}
QPushButton#directoryAdd:focus {border-color:#203c96;}
QPushButton#directoryAdd:pressed {background:#283fac;}
QPushButton#directoryAdd:disabled {background:#f1f3f8; color:#818da3; border-color:#dce2ed;}
QFrame#directoryEmpty {background:#fff; border:1px solid #e0e5ed; border-radius:14px;}
QFrame#directoryTools {background:transparent; border:0;}
QLineEdit#accountSearch, QComboBox#accountServiceFilter, QComboBox#accountRouteFilter {background:#fff;
    border:1px solid #dce1e9; color:#39455a; border-radius:10px; padding:3px 10px; min-height:28px; font-size:14px;}
QComboBox#accountServiceFilter:hover,QComboBox#accountRouteFilter:hover,QLineEdit#accountSearch:hover {
    border-color:#bdc9e6; background:#f8faff;}
QLineEdit#accountSearch:focus, QComboBox#accountServiceFilter:focus, QComboBox#accountRouteFilter:focus {
    border-color:#8497d7;
    background:#ffffff;}
"""


class AccountGrid(QWidget):
    COLUMN_WIDTH = 379

    def __init__(self, tiles, parent=None):
        super().__init__(parent)
        self.setObjectName("accountGrid")
        self.tiles = tiles
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(8, 6, 8, 12)
        self.grid.setHorizontalSpacing(16)
        self.grid.setVerticalSpacing(16)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        self.columns = 0
        self.visible_tiles = []
        for tile in self.tiles:
            tile.setParent(self)

    def filter(self, query, route, service="", default_target="desktop", tag=""):
        query = query.strip().casefold()
        self.visible_tiles = [
            tile for tile in self.tiles
            if (query in tile.display_name.casefold() or query in tile.note.casefold())
            and matches_tag(tile.account, tag)
            and (not route or tile.account.get("route", "chain") == route)
            and (not service or product_for(tile.account.get("target", default_target)) == service)
        ]
        self.reflow()
        return len(self.visible_tiles)

    def _columns(self):
        count = max(1, len(self.visible_tiles))
        margins = self.grid.contentsMargins()
        space = self.width() - margins.left() - margins.right()
        gap = self.grid.horizontalSpacing()
        capacity = max(1, (space + gap) // (self.COLUMN_WIDTH + gap))
        # Use the fewest columns that still fit the same number of rows (e.g. 2+2, not 3+1).
        rows = (count + capacity - 1) // capacity
        return (count + rows - 1) // rows

    def reflow(self):
        self.columns = self._columns()
        while self.grid.count():
            self.grid.takeAt(0)
        visible = set(self.visible_tiles)
        for tile in self.tiles:
            tile.setVisible(tile in visible)
        for column in range(max(self.columns, self.grid.columnCount())):
            self.grid.setColumnStretch(column, int(column < self.columns))
        for index, tile in enumerate(self.visible_tiles):
            row, column = divmod(index, self.columns)
            span = self.columns if not column and index == len(self.visible_tiles) - 1 else 1
            self.grid.addWidget(tile, row, column, 1, span)
        self.updateGeometry()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._columns() != self.columns:
            self.reflow()


class AccountDirectory(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.setStyleSheet(_STYLE)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        wrapper = QHBoxLayout(self)
        wrapper.setContentsMargins(0, 0, 0, 0)
        content = QWidget()
        wrapper.addWidget(content)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        controls = QVBoxLayout()
        controls.setContentsMargins(8, 0, 8, 0)
        controls.setSpacing(15)
        header = QHBoxLayout()
        header.setSpacing(8)
        title = label("账号管理", "title")
        title.setObjectName("directoryTitle")
        header.addWidget(title)
        self.count_label = label()
        self.count_label.setObjectName("directoryCount")
        header.addWidget(self.count_label, 0, Qt.AlignVCenter)
        header.addStretch()
        create = button("添加账号", "primary", window.account_form, "add")
        create.setObjectName("directoryAdd")
        create.setMinimumHeight(36)
        header.addWidget(create)
        if hasattr(window, "append_tools"):
            window.append_tools(header)
        controls.addLayout(header)

        tools = QFrame()
        tools.setObjectName("directoryTools")
        fields = QVBoxLayout(tools)
        fields.setContentsMargins(0, 0, 0, 0)
        fields.setSpacing(10)
        toolbar = QHBoxLayout()
        toolbar.setSpacing(10)
        self.search = search_box()
        self.search.setObjectName("accountSearch")
        self.search.setAccessibleName("搜索账号")
        self.search.setPlaceholderText("搜索账号名称或备注" if not getattr(window, "discreet", False) else "搜索账号编号")
        self.search.setToolTip("Ctrl+F 搜索，Esc 清除关键词")
        self.search.setMinimumHeight(36)
        self.search.setText(window.account_search)
        find_shortcut = QShortcut(QKeySequence.StandardKey.Find, self)
        find_shortcut.activated.connect(self.focus_search)
        clear_shortcut = QShortcut(QKeySequence(Qt.Key_Escape), self.search)
        clear_shortcut.setContext(Qt.WidgetShortcut)
        clear_shortcut.activated.connect(self.search.clear)
        clear_shortcut.setEnabled(bool(self.search.text()))
        self.search.textChanged.connect(lambda text: clear_shortcut.setEnabled(bool(text)))
        toolbar.addWidget(self.search, 1)
        self.services = Choice()
        self.services.setObjectName("accountServiceFilter")
        self.services.setAccessibleName("筛选默认启动应用")
        self.services.setToolTip("按账号的默认启动应用筛选")
        self.services.setFixedWidth(135)
        self.services.setMinimumHeight(36)
        self.services.addItem("全部应用", "")
        for key in ("gpt", "claude", "gemini", "antigravity"):
            self.services.addItem(PRODUCTS[key], key)
        self.services.setCurrentIndex(max(0, self.services.findData(window.account_service_filter)))
        toolbar.addWidget(self.services)
        self.routes = Choice()
        self.routes.setObjectName("accountRouteFilter")
        self.routes.setAccessibleName("筛选账号线路")
        self.routes.setFixedWidth(158)
        self.routes.setMinimumHeight(36)
        self.routes.addItem("全部线路", "")
        for key in ("subscription", "residential", "chain"):
            self.routes.addItem(ROUTE_LABELS[key], key)
        self.routes.setCurrentIndex(max(0, self.routes.findData(window.account_route_filter)))
        toolbar.addWidget(self.routes)
        fields.addLayout(toolbar)
        self.tags = TagStrip(window, self.apply_filters)
        fields.addWidget(self.tags)
        controls.addWidget(tools)
        layout.addLayout(controls)

        accounts = window.state["accounts"]
        # Keep the toolbar still while typing, even if the filter leaves just one card.
        content.setMaximumWidth(max(1140, len(accounts) * 640))
        pins = Counter(a["expected"] for a in accounts if a.get("expected"))
        self.grid = AccountGrid([
            AccountTile(window, account, window.account_products.get(account["id"]),
                        window.account_products.__setitem__, index=index, shared=pins[account.get("expected")])
            for index, account in enumerate(accounts, 1)
        ], self)
        layout.addWidget(self.grid)

        empty = self.empty = QFrame()
        empty.setObjectName("directoryEmpty")
        box = QVBoxLayout(empty)
        box.setContentsMargins(22, 36, 22, 36)
        box.setSpacing(12)
        box.addWidget(icon_label("search" if accounts else "user", "#7381a9", 24), 0, Qt.AlignCenter)
        box.addWidget(label("没有匹配的账号" if accounts else "暂无账号", "section"), 0, Qt.AlignCenter)
        if accounts:
            box.addWidget(button("清除筛选", "quiet", self.clear_filters), 0, Qt.AlignCenter)
        else:
            box.addWidget(label("添加账号后，可在这里管理线路、额度和会员时间。", "sub"), 0, Qt.AlignCenter)
            box.addWidget(button("查看账号教程", "quiet", lambda: window.open_guide("account")), 0, Qt.AlignCenter)
        layout.addWidget(empty)
        self.search.textChanged.connect(self.apply_filters)
        self.services.currentIndexChanged.connect(self.apply_filters)
        self.routes.currentIndexChanged.connect(self.apply_filters)
        self.apply_filters()
        self.timer = QTimer(self)
        self.timer.setInterval(30_000)
        self.timer.timeout.connect(self.refresh_times)
        self.timer.start()

    def focus_search(self):
        self.search.setFocus(Qt.ShortcutFocusReason)
        self.search.selectAll()

    def clear_filters(self):
        self.tags.select("", notify=False)
        self.search.clear()
        self.services.setCurrentIndex(0)
        self.routes.setCurrentIndex(0)
        self.apply_filters()
        self.search.setFocus()

    def focus_key(self):
        focused = self.focusWidget()
        if focused and focused.objectName() in ("tagChip", "tagManage", "cardMore", "reminderButton",
                                               "cardTrend", "resetStrip", "memberStrip"):
            tile = next((t for t in self.grid.visible_tiles if t.isAncestorOf(focused)), None)
            return focused.objectName(), tile.owner if tile else None
        return None

    def restore_view(self, scroll, offset, cursor, focus=None):
        scroll.verticalScrollBar().setValue(offset)
        if cursor is not None:
            self.search.setFocus(Qt.OtherFocusReason)
            self.search.setCursorPosition(cursor)
        elif focus:
            name, owner = focus
            parent = next((t for t in self.grid.visible_tiles if t.owner == owner), None) if owner else self
            target = parent.findChild(QPushButton, name) if parent else None
            (target or self.search).setFocus(Qt.OtherFocusReason)

    def apply_filters(self, *_):
        self.window.account_search = self.search.text()
        self.window.account_service_filter = self.services.currentData()
        self.window.account_route_filter = self.routes.currentData()
        count = self.grid.filter(self.window.account_search, self.window.account_route_filter,
                                 self.window.account_service_filter, self.window.state.get("target", "desktop"),
                                 self.window.account_tag_filter)
        total = len(self.grid.tiles)
        self.count_label.setText(f"{count} / {total}" if count != total else str(total))
        self.empty.setVisible(count == 0)
        self.grid.setVisible(count > 0)

    def refresh_times(self):
        if self.isVisible():
            for tile in self.grid.visible_tiles:
                tile.update_times()
                tile.update_exit()
