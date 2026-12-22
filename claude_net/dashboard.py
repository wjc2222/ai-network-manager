"""Six top-level destinations, account-aware launcher and scope-limited live stats."""
from datetime import datetime
from html import escape

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QSize, QTimer
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QLabel, QFrame, QHBoxLayout, QVBoxLayout, QSizePolicy, QPushButton, QGridLayout

from . import APP_NAME, __version__, desktop
from .model import ROUTE_LABELS, valid_exit_check, by_id
from .dialogs import safe_alias
from .entitlements import display_time, product_for, PRODUCTS, TimesDialog, set_times
from .panels import Traffic, volume
from .reminders import ReminderButton
from .route_trends import summary, MiniTrend
from .status_panel import StatusPanel
from .targets import TARGETS, WEB_PAIRS, BROWSER_HOSTS
from .desktop_option import add_target, desktop_option, unavailable
from .branding import tray_icon
from .theme import Choice, icon, icon_label, label, button, brand, row, divider, card


DESTINATIONS = ((0, "home"), (7, "users"), (5, "layers"), (2, "pulse"), (8, "wallet"), (10, "book"))
_NAV_COLORS = {0: "#4956cf", 7: "#7052ce", 5: "#3673cb", 2: "#098579", 8: "#b67222", 10: "#8850bd"}
PARENT = {1: 0, 3: 5, 4: 5, 6: 5, 11: 5}
MODE = {"up": "出口已验证", "testing": "正在验证", "failed": "验证失败", "lost": "线路中断",
        "idle": "未连接", "stopping": "正在停止", "stop_failed": "停止未确认"}
INK = "#465eda"


def _gradient(x, y, end_x, end_y, *stops):
    gradient = QLinearGradient(x, y, end_x, end_y)
    for at, color in stops:
        gradient.setColorAt(at, QColor(color))
    return gradient


class _Aurora(StatusPanel):
    """The landscape resizes with the panel. The badge keeps its aspect ratio."""

    def paintEvent(self, event):
        w, h = self.width(), self.height()
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            bounds = QPainterPath()
            bounds.addRoundedRect(QRectF(0, 0, w, h), 19, 19)
            p.setClipPath(bounds)
            p.fillPath(bounds, _gradient(0, h, w, 0, (0, "#18245c"), (.4, "#303994"),
                                       (.72, "#5552df"), (.91, "#556ff2"), (1, "#4ad5d6")))
            p.save()
            p.scale(w / 900, h / 176)
            # Three translucent folds with a brighter edge facing the light.
            for edge, bend, top, base in (
                ((295, 195, 535, 200, 550, -65, 950, 35), (649, 30, 611, 236), "#af87ff", "#6348e7"),
                ((370, 192, 590, 8, 703, 180, 930, -45), (776, 210, 624, 79), "#74ffed", "#3f86fa"),
                ((440, 194, 600, 185, 700, 88, 975, 119), (753, 132, 717, 223), "#a6baff", "#713ce3"),
            ):
                path = QPainterPath(QPointF(*edge[:2]))
                path.cubicTo(*edge[2:])
                glow = _gradient(380, 0, 900, 0, (0, "#00ffffff"), (.58, top), (1, "#caffffff"))
                p.setOpacity(.8)
                p.strokePath(path, QPen(glow, 1.25))
                path.cubicTo(*bend, *edge[:2])
                p.fillPath(path, _gradient(370, 150, 855, 35, (0, "#005564ff"), (.48, base), (1, top)))
            p.restore()
            if w < 800 and self.mode != "idle":
                p.fillPath(bounds, _gradient(0, 0, w, 0, (.3, "#00192776"),
                                           (.66, "#70192776"), (.78, "#00192776")))
            p.translate(w * .808, h * .5)
            scale = min(w / 790, 1.12)
            p.scale(scale, scale)
            self._badge(p)

    def _badge(self, p):
        live = self.mode == "up"
        warning = self.mode in ("failed", "lost", "stop_failed")
        light = "#8bffe5" if live else "#ffcf90" if warning else "#adf8ff"
        halo = QRadialGradient(0, 0, 129)
        halo.setColorAt(0, QColor("#cc2c26aa"))
        halo.setColorAt(.45, QColor("#80404cd8"))
        halo.setColorAt(1, QColor("#005677ff"))
        p.fillRect(QRectF(-129, -129, 258, 258), halo)
        p.save()
        p.rotate(-18)
        for rx, ry, alpha in ((95, 48, 140), (123, 63, 75)):
            p.setPen(QPen(QColor(230, 249, 255, alpha), 1))
            p.drawEllipse(QPointF(), rx, ry)
        p.setPen(Qt.NoPen)
        for x, y, r in ((-95, 0, 3), (75, -30, 2.6), (99, 37, 2), (-41, -59, 1.5)):
            p.setBrush(QColor("#30ffffff"))
            p.drawEllipse(QPointF(x, y), r * 2.8, r * 2.8)
            p.setBrush(QColor("#f0ffff"))
            p.drawEllipse(QPointF(x, y), r, r)
        p.restore()

        shield = QPainterPath(QPointF(0, -44))
        shield.cubicTo(17, -33, 36, -34, 36, -27)
        shield.cubicTo(36, 6, 38, 22, 0, 44)
        shield.cubicTo(-38, 22, -36, 6, -36, -27)
        shield.cubicTo(-36, -34, -17, -33, 0, -44)
        p.fillPath(shield.translated(0, 4), QColor("#694231b7"))
        p.fillPath(shield, _gradient(-21, -36, 26, 36, (0, "#ffffff"), (.37, light),
                                    (.6, "#8c96ff"), (1, "#edfaff")))
        p.strokePath(shield, QPen(QColor("#e6ffffff"), 1.2))
        p.scale(.88, .88)
        p.fillPath(shield, _gradient(-24, -33, 19, 38, (0, light), (.46, "#5869f4"), (1, "#3825ac")))
        p.save()
        p.setClipRect(QRectF(0, -45, 40, 90))
        p.fillPath(shield, QColor("#331326ae"))
        p.restore()
        p.setPen(QPen(QColor("#ffffff"), 5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        if live:
            p.drawLine(-13, -2, -4, 7)
            p.drawLine(-4, 7, 14, -11)
        elif warning:
            p.drawLine(0, -14, 0, 0)
            p.drawPoint(0, 10)
        else:
            for x in (-11, 0, 11):
                p.drawEllipse(QPointF(x, -2), 1.3, 1.3)


def emblem(key, color, tint, size=36):
    item = icon_label(key, color, 22)
    item.setFixedSize(size, size)
    item.setAlignment(Qt.AlignCenter)
    item.setStyleSheet(f"background:{tint}; border-radius:11px;")
    return item


def tool(name, glyph, text, fn):
    b = button("", "tool", fn, glyph)
    b.setObjectName(name)
    b.setFixedSize(36, 36)
    b.setToolTip(text)
    b.setAccessibleName(text)
    return b


class _Alerts(ReminderButton):
    def refresh(self):
        super().refresh()
        self.setText(str(self.manager.count) if self.manager.count else "")
        self.setToolTip(self.accessibleName())


class _ShortLabel(QLabel):
    """Fit even a long subscription name without increasing the card minimum."""
    def __init__(self, text):
        super().__init__()
        self.value = text
        self.setProperty("kind", "value")
        self.setTextFormat(Qt.PlainText)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setToolTip("<qt>" + escape(text) + "</qt>")

    def resizeEvent(self, event):
        self.setText(self.fontMetrics().elidedText(self.value, Qt.ElideMiddle, self.width()))
        super().resizeEvent(event)


class _ProfileSwitch(QPushButton):
    def __init__(self, title, on_click):
        super().__init__()
        self._name = title
        self.setProperty("kind", "secondary")
        self.setProperty("glyph", "user")
        self.setIcon(icon("user", "#576887", 17))
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName("切换到" + title)
        self.setToolTip("<qt>" + escape(title) + "</qt>")
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setMinimumWidth(55)
        self.setMaximumWidth(220)
        self.clicked.connect(on_click)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        visible = self.fontMetrics().elidedText(self._name, Qt.ElideMiddle, max(1, self.width()-53))
        self.setText(visible.replace("&", "&&"))


class _HomeFit(QObject):
    """The viewport, not the height of the previous page, determines available space."""
    def __init__(self, window, hero, shortcuts, *, welcome=False):
        root = window.layout.parentWidget()
        super().__init__(root)
        self.page = root
        self.viewport = window.scroll.viewport()
        self.hero = hero
        self.shortcuts = shortcuts
        self.welcome = welcome
        self.viewport.installEventFilter(self)
        root.fitter = self
        self.sizes = None
        self.fit()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Resize and watched is self.viewport:
            self.fit()
        return False

    def fit(self):
        h, w = self.viewport.height(), self.viewport.width()
        dense = h < 725
        compact = w < 800
        # Short screens retain the original navigation, without a redundant row of links.
        visible = self.welcome or h >= 790
        margin = 16 if compact else 26 if w < 1260 else 34
        gap = 9 if dense else 14 if h < 895 else 20
        hero_height = max(146, min(280, int(h * .212)))
        if self.welcome:
            hero_height = min(305,max(178,int(h*.31)))
        signature = (margin, gap, dense, visible, hero_height, h >= 920, h >= 940, h >= 970, h >= 1100, h >= 1180 and not compact)
        if self.sizes == signature:
            return
        self.sizes = signature
        main = self.page.layout()
        main.setContentsMargins(margin, 13 if dense else 22, margin, 12 if dense else 19)
        main.setSpacing(gap)
        self.hero.setMinimumHeight(hero_height)
        self.hero.setMaximumHeight(max(340 if self.welcome else 250, hero_height, self.hero.minimumSizeHint().height()))

        if not self.welcome:
            self.hero.layout().setContentsMargins(22, 12 if dense else 18, 22, 12 if dense else 18)
            self.hero.layout().setSpacing(6 if dense else 11)
            title = self.hero.findChild(QLabel, "networkHeadline")
            if title:
                title.setStyleSheet("color:white;font-size:32px;font-weight:700;" if h >= 940 and not compact else "")
        self.shortcuts.setMinimumHeight((76 if h >= 920 else 66) if visible else 0)
        self.shortcuts.setVisible(visible)
        accounts = self.page.findChild(QFrame,"profileShortcuts")
        if accounts:
            accounts.setVisible(h >= 970)
        readings = self.page.findChild(QFrame, "lineReadings")
        if readings:
            readings.setVisible(h >= 1100)
        other_times = self.page.findChild(QFrame, "otherServiceTimes")
        if other_times:
            other_times.setVisible(h >= 1180 and not compact)


def _shortcut(key, title, text, glyph, ink, tint, on_click):
    tile = button("", fn=on_click)
    tile.setObjectName(key)
    tile.setAccessibleName(title+" · "+text)
    tile.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    tile.setMinimumHeight(64)
    tile.setMaximumHeight(88)
    tile.setStyleSheet("""
        QPushButton {padding:0px; min-height:64px; border-radius:13px; border:1px solid #dce3ef;background:#ffffff;}
        QPushButton:hover {background:#fafbff;border-color:#a8b4e7;}
        QPushButton:focus {border-color:#606bd9;}
        QPushButton:pressed {background:#e7ebff;}
    """)
    content = QHBoxLayout(tile)
    content.setContentsMargins(12, 7, 11, 7)
    content.setSpacing(9)
    content.addWidget(emblem(glyph, ink, tint))
    values = QVBoxLayout()
    values.setSpacing(1)
    values.addStretch()
    values.addWidget(label(title,"sub"))
    values.addWidget(_ShortLabel(text))
    values.addStretch()
    content.addLayout(values,1)
    content.addWidget(icon_label("forward", "#7f8aaa", 15))
    for child in tile.findChildren(QLabel):
        child.setAttribute(Qt.WA_TransparentForMouseEvents)
    tile.setToolTip("<qt>"+escape(tile.accessibleName())+"</qt>")
    return tile


class Dashboard:
    def build_sidebar(self, root):
        side = QFrame()
        side.setObjectName("side")
        side.setFixedWidth(188)
        root.addWidget(side)
        v = QVBoxLayout(side)
        v.setContentsMargins(12, 24, 12, 19)
        v.setSpacing(8)
        logo = icon_label(brand(39), size=39)
        logo.setObjectName("sidebarBrandIcon")
        header = row(5, logo, label(APP_NAME, "brand"), None)
        header.setSpacing(9)
        v.addLayout(header)
        v.addSpacing(22)
        self.nav = {}
        for page, glyph in DESTINATIONS:
            if page == 8:
                v.addSpacing(6)
                v.addWidget(divider())
                v.addSpacing(6)
            name = self.pages[page]
            item = button("   " + name, "nav", lambda _, i=page: self.goto(i), glyph)
            item.setObjectName(f"module_{page}")
            item.setAccessibleName(name)
            item.setCheckable(True)
            item.setIconSize(QSize(19, 19))
            self.nav[page] = item
            v.addWidget(item)
        v.addStretch()
        v.addWidget(divider())
        v.addSpacing(5)
        self.indicator = label()
        self.indicator.setFixedSize(8, 8)
        self.side_status = label("", "sub")
        footer = row(3, self.indicator, self.side_status, None, label("v" + __version__, "muted"), 2)
        footer.setSpacing(7)
        v.addLayout(footer)

    def sync_sidebar(self):
        for i, item in self.nav.items():
            on = i == PARENT.get(self.navindex, self.navindex)
            item.setChecked(on)
            item.setIcon(icon(item.property("glyph"), "#ffffff" if on else _NAV_COLORS[i], 19))
        status = MODE[self.mode]
        self.side_status.setText(status)
        color = {"up": "#1eb289", "failed": "#d25442", "stop_failed": "#d25442",
                 "testing": "#e6a33d", "lost": "#e6a33d"}.get(self.mode, "#97a5bc")
        self.indicator.setStyleSheet(f"background:{color};border-radius:4px")
        if self.tray:
            if self.tray.property("lineMode") != self.mode:
                self.tray.setIcon(tray_icon(self.mode))
                self.tray.setToolTip(APP_NAME + " · " + status)
                self.tray.setProperty("lineMode", self.mode)

    def display_owner(self, owner, name, *, subscription=False):
        if not self.discreet:
            return name
        group, prefix = ("subscriptions", "订阅") if subscription else ("accounts", "账号")
        for i, item in enumerate(self.state[group], 1):
            if item["id"] == owner:
                return f"{prefix} {i:02}"
        return prefix

    def toggle_discreet(self):
        self.mask_home()
        self.reveal = None
        self.discreet = not self.discreet
        self.account_search = ""
        self.mask_subscription_names = self.discreet or self.state.get("hide_nodes", self.state.get("privacy", False))
        self.node_view = {}
        self.draw()

    def append_tools(self, layout):
        controls = QHBoxLayout()
        controls.setSpacing(7)
        owner = self.selected()
        if owner:
            if self.navindex == 0:
                controls.addWidget(label("当前账号", "sub"))
            picker = Choice()
            picker.setObjectName("accountPicker")
            picker.setAccessibleName("当前账号")
            picker.setFixedWidth(160)
            for num, a in enumerate(self.state["accounts"], 1):
                name = f"账号 {num:02}" if self.discreet else a["name"]
                picker.addItem(icon("user", "#5669b9", 16), name, a["id"])
            picker.setCurrentIndex(picker.findData(owner["id"]))
            picker.setToolTip("<qt>" + escape(picker.currentText()) + "</qt>")
            picker.insertSeparator(picker.count())
            picker.addItem(icon("add", INK, 16), "添加账号", "")
            picker.setEnabled(not self.pending_account and self.mode not in ("stopping", "stop_failed"))
            def activate(index):
                new = picker.itemData(index)
                picker.setCurrentIndex(picker.findData(self.state["selected"]))
                if new:
                    self.switch(new)
                elif new == "":
                    self.account_form()
            picker.activated.connect(activate)
            controls.addWidget(picker)
        veil = tool("privacyToggle", "eyeOff" if self.discreet else "eye",
                    "退出隐私模式" if self.discreet else "隐私模式 · 隐藏列表账号名、出口和节点", self.toggle_discreet)
        veil.setCheckable(True)
        veil.setChecked(self.discreet)
        controls.addWidget(veil)
        bell = _Alerts(self)
        bell.setProperty("kind", "tool")
        controls.addWidget(bell)
        settings = tool("openSettings", "gear", "返回上一页" if self.navindex == 9 else "设置",
                        lambda: self.goto(self.settings_origin if self.navindex == 9 else 9))
        settings.setCheckable(True)
        settings.setChecked(self.navindex == 9)
        controls.addWidget(settings)
        layout.addLayout(controls)

    def home(self):
        a = self.selected()
        self.heading("概览")
        if not a:
            self._welcome()
            return
        hero = self._line_panel(a)
        target = self.preference("target", "desktop")
        review = button("本人已核对" if self.identity_reviewed(target) else "登录核对", "quiet",
                        self.login_review, "lock")
        review.setObjectName("loginReview")
        review.setEnabled(not self.pending_account and self.mode not in ("stopping","stop_failed"))
        start_row = row(label("快速启动", "section"))
        opened = [spec.title for key, spec in TARGETS.items() if key in self.app_open]
        if opened:
            running = label("运行中　" + "　/　".join(opened), "sub")
            running.setObjectName("runningWindows")
            running.setWordWrap(True)
            start_row.addWidget(running, 1)
        else:
            start_row.addStretch()
        start_row.addWidget(review)
        start_row.addWidget(button("隔离详情", "quiet", lambda: self.isolation_details(a), "shield"))
        self.layout.addLayout(start_row)
        choices = QHBoxLayout()
        choices.setSpacing(14)
        for group in ("OpenAI", "Claude", "Google"):
            choices.addWidget(self._launcher(a["id"], group, target), 1)
        self.layout.addLayout(choices)
        panels = QHBoxLayout()
        panels.setSpacing(14)
        panels.addWidget(self._live_traffic(a), 6)
        panels.addWidget(self._schedule(a, target), 5)
        self.layout.addLayout(panels, 5)
        shortcuts = self._network_shortcuts(a)
        self.layout.addWidget(shortcuts)
        others = [x for x in self.state["accounts"] if x["id"]!=a["id"]]
        if others and not self.discreet:
            profiles = QFrame()
            profiles.setObjectName("profileShortcuts")
            profiles.setStyleSheet("QFrame#profileShortcuts{border:1px solid #dce3ef; background:#ffffff; border-radius:13px;}")
            items = QHBoxLayout(profiles)
            items.setContentsMargins(15,11,14,11)
            items.setSpacing(10)
            items.addWidget(icon_label("users","#7256bb",19))
            items.addWidget(label("切换账号","value"))
            for account in others[:3]:
                switch = _ProfileSwitch(account["name"], lambda _, k=account["id"]: self.switch(k))
                switch.setEnabled(not self.pending_account and self.mode not in ("stopping","stop_failed") and not self.busy)
                items.addWidget(switch,1)
            items.addStretch(1)
            items.addWidget(button("全部账号","quiet",lambda:self.goto(7),"forward"))
            self.layout.addWidget(profiles)
        _HomeFit(self, hero, shortcuts)
        self.layout.addLayout(row(icon_label("shield", "#7686a6", 15),
            label("仅保护受管窗口，日常标签页保持原路线。未启用系统级防直连。", "muted"),
            None, button("环境检测", "quiet", lambda: self.goto(2), "scan")))

    def _network_shortcuts(self, a):
        bar = QFrame()
        bar.setObjectName("networkShortcuts")
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(0,0,0,0)
        layout.setSpacing(14)
        sub = by_id(self.state["subscriptions"], a.get("sub",""))
        if sub:
            name = self.display_owner(sub["id"], safe_alias(sub["name"], "订阅"), subscription=True)
            if not self.discreet and sum(s["name"] == sub["name"] for s in self.state["subscriptions"])>1:
                stamp = sub.get("expiry")
                if type(stamp) is int:
                    stamp = datetime.fromtimestamp(stamp).strftime("%Y-%m-%d")
                name += " · "+(stamp if isinstance(stamp,str) and stamp else str(self.state["subscriptions"].index(sub)+1))
        else:
            name = "浏览订阅" if self.state["subscriptions"] else "导入订阅"
        def open_nodes():
            if self.selected() and self.selected()["id"]==a["id"]:
                self.node_view={"sid":a.get("sub","")}
                self.goto(6)
        layout.addWidget(_shortcut("homeSubscription", "订阅与节点", name, "layers",
                                   "#4854bd","#e9edff",open_nodes),1)
        if a.get("residential"):
            from .proxy_pages import protocol
            line = protocol(a["residential"]) + (" · 订阅前置" if a.get("sub") else " · 免前置")
            layout.addWidget(_shortcut("homeResidential","家宽代理",line,"globe",
                                       "#10776a","#e2f5ee",lambda:self.goto(11)),1)
        else:
            line = "固定节点" if a.get("front") else "自动选择"
            layout.addWidget(_shortcut("homeLine","我的线路",line,"route",
                                       "#10776a","#e2f5ee",lambda:self.goto(5)),1)
        count = len(self.app_open)
        info = (f"{count} 个受管入口" if count else "暂无受管窗口")
        layout.addWidget(_shortcut("homeConnections","连接详情",info,"signal",
                                   "#814bc3","#f2ebff",lambda:self.goto(3)),1)
        return bar

    def _welcome(self):
        hero = _Aurora("idle")
        hero.setMinimumHeight(222)
        body = QVBoxLayout(hero)
        body.setContentsMargins(30, 26, 30, 26)
        body.addStretch()
        body.addWidget(label("配置第一个工作区", "hero"))
        caption = label("选择账号和线路，验证出口后就能打开应用。", "sub")
        caption.setStyleSheet("color:#e1e7ff;font-size:14px;")
        body.addWidget(caption)
        body.addSpacing(14)
        start = button("开始配置", "launch", self.account_form, "arrow")
        start.setObjectName("startSetup")
        body.addLayout(row(start, button("查看图解", "webAlt", lambda: self.open_guide("start")), None))
        body.addStretch()
        self.layout.addWidget(hero, 4)
        self.layout.addWidget(label("选择线路开始配置", "section"))
        group = QHBoxLayout()
        group.setSpacing(14)
        for glyph, title, desc, topic, color, tint in (
            ("layers", "仅用订阅", "一条订阅链接或本地 YAML 文件。", "subscription", INK, "#edf0ff"),
            ("globe", "家宽免前置", "可直接连接的家宽代理，支持检测出口。", "residential", "#198471", "#e4f6f1"),
            ("route", "订阅前置 + 家宽", "用订阅节点连接家宽代理，再核对出口。", "routes", "#8053c9", "#f1ecff")):
            tile, v = card(10)
            v.setContentsMargins(17, 18, 17, 14)
            mode = {"subscription":"subscription", "residential":"residential", "routes":"chain"}[topic]
            v.addLayout(row(emblem(glyph, color, tint), label(title, "section"), None))
            detail = label(desc, "sub")
            detail.setWordWrap(True)
            detail.setMinimumHeight(37)
            v.addWidget(detail)
            path = QFrame()
            path.setObjectName("welcomePath")
            path.setStyleSheet(f"QFrame#welcomePath {{background:{tint};border-radius:11px;}}")
            path.setMinimumHeight(48)
            path.setMaximumHeight(114)
            hops = QHBoxLayout(path)
            hops.setContentsMargins(6,6,6,6)
            hops.setSpacing(3)
            hops.addStretch()
            for point in ("box", "layers", "wifi", "globe"):
                if point=="layers" and mode=="residential" or point=="wifi" and mode=="subscription":
                    continue
                if point != "box":
                    hops.addWidget(icon_label("arrow", color, 15))
                hops.addWidget(icon_label(point, color, 21))
            hops.addStretch()
            path.setAccessibleName(title)
            v.addWidget(path,1)
            go = button("选用", "quiet", lambda _, m=mode: self.account_form(preset_route=m), "arrow")
            go.setObjectName("preset_"+mode)
            go.setAccessibleName("使用"+title+"添加账号")
            go.setEnabled(self._can_edit_route())
            v.addLayout(row(button("看图示", "quiet", lambda _, k=topic: self.open_guide(k), "book"), None, go))
            group.addWidget(tile, 1)
        self.layout.addLayout(group, 4)
        count = len(self.state["subscriptions"])
        shortcut = _shortcut("homeSubscription","Clash 订阅",
                             f"已导入 {count} 份，查看节点" if count else "扫描本机或导入订阅",
                             "layers","#4956cf","#e9edff",lambda:self.goto(6))
        self.layout.addWidget(shortcut)
        _HomeFit(self, hero, shortcut, welcome=True)

    def _line_panel(self, a):
        hero = _Aurora(self.mode)
        hero.setMinimumHeight(176)
        body = QVBoxLayout(hero)
        body.setContentsMargins(26, 20, 26, 20)
        body.setSpacing(9)
        active = self.mode in ("up", "testing", "lost", "stopping", "stop_failed")
        headline = {"idle":"线路未连接", "testing":"正在验证线路  "+self.attempt,
                    "up":"线路已连接", "lost":"线路中断，正在重试"}.get(self.mode, MODE[self.mode])
        status = label(headline, "hero")
        status.setObjectName("networkHeadline")
        panel = row(status)
        note = ""
        if self.mode == "up" and self.last_check:
            note = "出口已验证  " + self.last_check
        elif self.mode == "idle" and valid_exit_check(a.get("exit_check")):
            previous = a["exit_check"]
            result = {"passed":"通过", "failed":"失败", "mismatch":"出口不符",
                      "interrupted":"中断"}[previous["result"]]
            stamp = datetime.fromtimestamp(previous["at"]).strftime("%m-%d %H:%M")
            note = f"上次核验{result}  {stamp}"
        elif self.mode == "lost":
            note = "正在关闭受管窗口"
        elif self.mode == "failed":
            note = "正在结束会话" if self.session.active else "线路已停止"
        elif self.mode == "stop_failed":
            note = "请重试停止"
        if note:
            checked = label(note, "sub")
            checked.setObjectName("networkEvidence")
            checked.setStyleSheet("color:#e4ecff")
            panel.addWidget(checked)
        if (self.mode == "up" and self.front and a.get("sub")
                and not (self.discreet or self.mask_subscription_names)):
            node = label("", "sub")
            node.setText(node.fontMetrics().elidedText(self.front, Qt.ElideMiddle, 150))
            node.setToolTip("<qt>" + escape(self.front) + "</qt>")
            node.setStyleSheet("color:#d4e1ff")
            panel.addWidget(node)
        panel.addStretch()
        body.addStretch(1)
        body.addLayout(panel)
        actual = self.measured_home_exit()
        latency = summary(a.get("route_samples"))["latency_ms"]
        wrap = row()
        wrap.setSpacing(9)
        def detail(text, emph=False):
            el = label(text)
            el.setStyleSheet("color:#ffffff; font-size:14px; font-weight:600" if emph else "color:#dbe5ff; font-size:14px")
            wrap.addWidget(el)
            return el
        detail(ROUTE_LABELS[a.get("route","chain")], True)
        detail("  ·  ")
        detail("出口不符" if self.mode=="failed" and actual else
               "订阅出口" if a.get("route")=="subscription" else "家宽出口")
        f = detail(self.home_ip(actual) if actual else "检测中…" if self.mode == "testing" else "待检测", True)
        f.setObjectName("homeExitIP")
        if actual and not self.discreet:
            eye = self.ip_button()
            eye.setStyleSheet("QPushButton {background:#edf1ff;border:1px solid #bac9f5;min-height:22px;border-radius:7px;} QPushButton:hover {background:#dde6ff;} QPushButton:pressed {background:#c6d5ff;}")
            wrap.addWidget(eye)
        if self.mode=="up":
            detail("  ·  ")
            delay = f"{latency:.0f} ms" if latency is not None else "延时未测"
            detail(delay, True).setToolTip("最近一次双点核验的平均响应时间")
        wrap.addStretch()
        body.addLayout(wrap)
        if self.mode in ("failed", "stop_failed") and self.last_error:
            err = label(self.last_error)
            err.setWordWrap(True)
            err.setStyleSheet("color:#ffe0c9;")
            err.setMaximumWidth(460)
            body.addWidget(err)
        body.addSpacing(3)
        actions = QHBoxLayout()
        if active:
            stop = button("重试停止" if self.mode=="stop_failed" else "停止线路", "launch", self.stop_line, "power")
            stop.setEnabled(self.mode != "stopping")
            actions.addWidget(stop)
        if self.mode in ("up","idle","failed"):
            verify = button("复测中…" if self.rechecking else "复测出口" if active else "验证线路",
                            "webAlt" if active else "launch", self.check_exit)
            if not active:
                verify.setIcon(icon("scan", "#4956cf", 18))
                verify.setIconSize(QSize(18, 18))
            verify.setEnabled(self.can_probe_exit(a["id"]))
            actions.addWidget(verify)
        actions.addWidget(button("线路详情" if active else "配置网络", "webAlt",
                                 lambda: self.goto(1 if active else 5)))
        scope = self.route_scope()
        if scope and not self.discreet:
            def lookup():
                if scope != self.route_scope() or not self.session.is_verified(scope[1], scope[2]):
                    return
                self.environment_tab = "sites"
                self.goto(2)
                self.site(0)
            locate = button("查询 IP 归属", "webAlt", lookup)
            locate.setObjectName("lookupIP")
            locate.setToolTip("使用专用线路打开 ip.net.coffee，检测网站可见出口 IP")
            actions.addWidget(locate)
        if self.mode in ("failed", "stop_failed"):
            actions.addWidget(button("排查问题", "webAlt", lambda: self.open_guide("troubleshoot")))
        actions.addStretch()
        body.addLayout(actions)
        body.addStretch(1)
        self.layout.addWidget(hero, 4)
        return hero

    def _launcher(self, owner, group, target):
        service = self.services[group]
        default = self.service_target(group)
        current = TARGETS[target].service == group
        box, items = card(0)
        box.setObjectName("serviceCard")
        box.setProperty("current", current)
        items.setContentsMargins(0, 0, 0, 0)
        accent, tint, edge, hover, pressed = {
            "OpenAI": ("#10776a", "#e9f8f3", "#c1e4dc", "#d7f3e9", "#bbe6db"),
            "Claude": ("#ae4e28", "#fff2e8", "#f2d4bf", "#ffe6d5", "#ffd4ba"),
            "Google": ("#554ec5", "#f1efff", "#dcd7fb", "#e6e3ff", "#d5cfff"),
        }[group]
        frame = QColor(service.accent).lighter(148).name() if current else edge
        dark = QColor(accent).darker(115).name()
        deep = QColor(accent).darker(136).name()
        box.setStyleSheet(f"""
            QFrame#serviceCard {{border:0; background:transparent;}}
            QPushButton[kind="serviceTitle"] {{
                text-align:left; padding:0 13px; background:{tint}; color:#202942;
                border:1px solid {frame}; border-bottom-color:{edge};
                border-radius:0; border-top-left-radius:14px; border-top-right-radius:14px;
                min-height:43px; font-size:17px; font-weight:650;}}
            QPushButton[kind="serviceTitle"]:enabled:hover {{background:{hover};}}
            QPushButton[kind="serviceTitle"]:enabled:pressed {{background:{pressed};}}
            QFrame#launchBar {{background:white; border:1px solid {frame}; border-top:0;
                border-bottom-left-radius:14px; border-bottom-right-radius:14px;}}
            QFrame#serviceCard QComboBox {{background:#fff; border-color:#dce2ee; padding-left:7px;}}
            QFrame#serviceCard QComboBox:hover, QFrame#serviceCard QComboBox:focus {{border-color:{accent};}}
            QPushButton[kind="openService"]:enabled {{
                color:{'white' if current else accent}; background:{accent if current else tint};
                border:1px solid {frame}; font-weight:600;}}
            QPushButton[kind="openService"]:enabled:hover {{background:{dark if current else hover};}}
            QPushButton[kind="openService"]:enabled:pressed {{background:{deep if current else pressed};}}
            QPushButton:enabled:focus {{border-color:#233caa;}}
            QPushButton:disabled {{background:#f2f4f9; border-color:#dbe1ef; color:#788599;}}
        """)
        name = button(service.title, "serviceTitle", lambda: self.change_target(default))
        name.setIcon(icon(service.icon, service.accent, 24))
        name.setIconSize(QSize(24, 24))
        name.setObjectName("group_"+group)
        name.setCheckable(True)
        name.setChecked(current)
        name.setEnabled(self.can_change_target())
        name.setToolTip("选择 "+service.title+"，查看对应的额度与会员")
        if current:
            selected = icon_label("check", "#ffffff", 14)
            selected.setFixedSize(20, 20)
            selected.setAlignment(Qt.AlignCenter)
            selected.setAttribute(Qt.WA_TransparentForMouseEvents)
            selected.setStyleSheet(f"background:{accent};border-radius:10px")
            mark = row(None, selected)
            mark.setContentsMargins(0, 0, 14, 0)
            name.setLayout(mark)
        items.addWidget(name)
        picker = Choice()
        picker.setObjectName("entry_"+group)
        picker.setAccessibleName(service.title+" 打开方式")
        picker.setMinimumContentsLength(3)
        picker.setMinimumWidth(70)
        picker.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        if group == "OpenAI":
            desktop_option(picker, compact=True)
        for k,title in ((service.web, "Edge 网页"),(WEB_PAIRS[service.web], "Chrome 网页"),
                        (service.app, {"desktop":"Claude Desktop", "gpt_app":"Edge 应用模式",
                                       "antigravity":"Antigravity"}[service.app])):
            add_target(picker, title + ("  ✓" if k in self.app_open else ""), k)
        picker.setCurrentIndex(picker.findData(default))
        picker.setToolTip(picker.currentText()+" · 切换入口后点击右侧打开")
        picker.activated.connect(lambda i: self.change_target(picker.itemData(i)))
        picker.setEnabled(self.can_change_target())
        opened = default in self.app_open
        launch = button("已打开" if opened else "打开", "openService", lambda: self.launch_entry(default, owner))
        launch.setObjectName("launch_"+default)
        launch.setProperty("current", current)
        launch.setFixedSize(55 if opened else 49, 36)
        program = BROWSER_HOSTS.get(default)
        missing = False
        if program:
            try:
                if program == "Chrome":desktop.chrome_executable()
                else:desktop.edge_executable()
            except desktop.DesktopError:
                missing = True
        info = f"{program} 未找到，请切换入口" if missing else ("已启动 " if opened else
               "打开 " if self.mode == "up" else "验证并打开 ") + TARGETS[default].title
        if unavailable(default):
            info = "macOS 暂不支持此桌面端，请选择网页入口。"
            picker.setPlaceholderText("请选择网页入口")
            picker.setToolTip(info)
        launch.setToolTip(info)
        launch.setAccessibleName(info)
        launch.setEnabled(not missing and not unavailable(default) and not opened and self.can_change_target())
        if missing:
            picker.setToolTip(info)
            picker.setItemText(picker.currentIndex(), program+" 未找到")
        bar = QFrame()
        bar.setObjectName("launchBar")
        line = QHBoxLayout(bar)
        line.setContentsMargins(10, 11, 10, 11)
        line.setSpacing(6)
        line.addWidget(picker, 1)
        line.addWidget(launch)
        items.addWidget(bar)
        return box

    def launch_entry(self, key, owner):
        if (not self.selected() or self.state["selected"] != owner or
                key in self.app_open or not self.can_change_target()):
            return
        if self.change_target(key):
            self.start(key)

    def _live_traffic(self, a):
        panel, v = card(8)
        v.setContentsMargins(17, 13, 17, 13)
        v.addLayout(row(icon_label("pulse", "#4956cf", 20), label("实时流量", "section"),None,
                        button("查看详情","quiet",lambda:self.goto(1),"chart")))
        self.home_down = label("", "value")
        self.home_up = label("", "value")
        band = QFrame()
        band.setObjectName("liveRates")
        band.setMaximumHeight(45)
        rates = QHBoxLayout(band)
        rates.setContentsMargins(0,0,0,0)
        for direction, glyph, color, value in (("下载", "download", "#4956cf", self.home_down),
                                                ("上传", "upload", "#078171", self.home_up)):
            value.setStyleSheet(f"color:{color}; font-size:15px; font-weight:600;")
            line = row(icon_label(glyph, color, 16), label(direction, "sub"), value, None)
            line.setSpacing(5)
            rates.addLayout(line, 1)
        v.addWidget(band)
        self.home_graph = Traffic(self.history)
        self.home_graph.setMinimumHeight(78)
        v.addWidget(self.home_graph, 3)
        trend = summary(a.get("route_samples"))
        details = QFrame()
        details.setObjectName("lineReadings")
        readings = QVBoxLayout(details)
        readings.setContentsMargins(4,4,4,4)
        readings.setSpacing(8)
        last = self.last_check if self.mode == "up" and self.last_check else "暂无记录"
        if self.mode != "up" and valid_exit_check(a.get("exit_check")):
            last = datetime.fromtimestamp(a["exit_check"]["at"]).strftime("%Y-%m-%d %H:%M")
        samples = f"{trend['passed']} / {trend['count']} 次" if trend["count"] else "暂无记录"
        for key, title, value in (
            ("clock", "最近核验", last),
            ("refresh", "复测间隔", f"{self.preference('interval', 60)} 秒"),
            ("shield", "近期核验通过", samples),
            ("box", "受管窗口", f"{len(self.app_open)} 个" if self.app_open else "未打开"),
        ):
            readings.addLayout(row(icon_label(key, "#6475a1", 16), label(title,"sub"), None, label(value,"value")), 1)
        v.addWidget(details, 1)
        if trend["count"]:
            recent = trend["latency_ms"]
            tip = f"上次核验 {recent} ms" if recent is not None else f"已记录 {trend['count']} 次核验"
            def history():
                from .account_tile import TrendDialog
                current = self.selected()
                if not current or current["id"]!=a["id"] or self.closing:return
                dialog = TrendDialog(self, current)
                try:dialog.exec()
                finally:dialog.deleteLater()
            self.home_hint = _shortcut("homeTrend","线路趋势",tip,"chart","#4956cf","#e8ebff",history)
        elif self.mode in ("failed","lost","stop_failed"):
            self.home_hint = _shortcut("homeRepair","线路异常","查看排查步骤","pulse","#ad5326","#fff1e4",
                                       lambda:self.open_guide("troubleshoot"))
        else:
            self.home_hint = _shortcut("homeRoute","我的线路","查看节点与出口","route",
                                       "#18756d","#e1f6f0", lambda:self.goto(5))
        v.addWidget(self.home_hint, 1)
        self.refresh_home_stats()
        rate = str(trend["rate"])+"%" if trend["count"] else "未测"
        spark = MiniTrend(a.get("route_samples"))
        spark.setVisible(bool(trend["count"]))
        spark.setMaximumWidth(92)
        speed = button("测速结果" if self.speed_result else "取消测速" if self.speed_busy else "线路测速",
                       "quiet", (lambda: self.goto(1)) if self.speed_result else self.test_speed, "pulse")
        speed.setEnabled(bool(self.speed_result or self.speed_busy or (self.route_scope() and not self.busy)))
        speed.setToolTip("验证线路后可以测速" if not speed.isEnabled() else speed.text())
        v.addLayout(row(label("核验通过率  "+rate, "sub"), spark, None, speed))
        return panel

    def refresh_home_stats(self):
        if self.navindex != 0 or not self.selected() or not hasattr(self, "home_graph"):
            return
        for i, value in enumerate((self.home_down, self.home_up)):
            value.setText(volume(self.history[-1][i])+"/s" if self.history else "未采样")
        self.home_graph.setVisible(bool(self.history))
        self.home_hint.setVisible(not self.history)
        self.home_graph.update()

    def _schedule(self, a, target):
        product = product_for(target)
        panel, v = card(9)
        v.setContentsMargins(18, 13, 16, 13)
        record = a.get("service_times", {}).get(product, {})
        owner = a["id"]
        def edit(_checked=False, service=product):
            if self.state["selected"] != owner or self.pending_account:return
            current = self.selected().get("service_times", {}).get(service, {})
            dialog = TimesDialog(self,service,current)
            if dialog.exec() and self.state["selected"] == owner and not self.pending_account:
                if self.save(lambda d:set_times(d,owner,service,dialog.record)):
                    self.draw()
            dialog.deleteLater()
        edit_button = button("编辑时间","quiet",edit)
        edit_button.setObjectName("editServiceTimes")
        edit_button.setEnabled(not self.pending_account and not self.closing)
        v.addLayout(row(label(PRODUCTS[product]+" · 额度与会员","section"),None,edit_button))
        values = []
        for key, title in (("reset","额度重置"),("expiry","会员到期")):
            value = label("", "value")
            value.setObjectName("value_"+key)
            when = label("", "sub")
            values.append((key, value, when))
            glyph, color = ("clock", "#7252c5") if key == "reset" else ("wallet", "#bf642c")
            block = QVBoxLayout()
            block.setSpacing(4)
            block.addStretch()
            block.addLayout(row(icon_label(glyph, color, 17), label(title,"sub"),None,value))
            block.addWidget(when,0,Qt.AlignRight)
            block.addStretch()
            v.addLayout(block,1)
        others=QFrame()
        others.setObjectName("otherServiceTimes")
        grid=QGridLayout(others)
        grid.setContentsMargins(0,8,0,8)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(10)
        grid.addWidget(divider(),0,0,1,4)
        for col, title in enumerate(("其他平台","额度重置","会员到期")):
            grid.addWidget(label(title,"sub"),1,col)
        grid.setColumnStretch(1,1)
        grid.setColumnStretch(2,1)
        for index, key in enumerate((k for k in PRODUCTS if k!=product),start=2):
            grid.addWidget(label(PRODUCTS[key],"value"),index,0)
            times=a.get("service_times",{}).get(key,{})
            for col, kind in enumerate(("reset","expiry"),start=1):
                stamp, _ = display_time(kind,times.get(kind))
                field = _ShortLabel(stamp)
                field.setProperty("kind","sub")
                field.setAccessibleName(stamp)
                grid.addWidget(field,index,col)
            action = button("编辑","quiet",lambda _, k=key:edit(service=k))
            action.setObjectName("editTimes_"+key)
            action.setAccessibleName("编辑"+PRODUCTS[key]+"时间")
            action.setEnabled(edit_button.isEnabled())
            grid.addWidget(action,index,3)
        v.addWidget(others,2)
        v.addWidget(divider())
        sub = self.reminders.by_subscription.get(a.get("sub",""))
        info = sub.status if sub else "未记录" if a.get("sub") else "未绑定"
        v.addLayout(row(icon_label("layers", "#0b897b", 17), label("订阅到期", "sub"),None,
                        button(info,"quiet",self.reminders.open_center,"bell")))
        def tick():
            for key, value, when in values:
                stamp, diff = display_time(key,record.get(key))
                value.setText(stamp)
                when.setText(diff)
                when.setVisible(bool(diff))
        tick()
        timer = QTimer(panel)
        timer.timeout.connect(tick)
        timer.start(15000)
        return panel
