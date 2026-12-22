"""Offline, read-only help for the manager and its configuration dialogs."""
from pathlib import Path
import sys
from typing import NamedTuple

from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from .theme import button, card, icon_label, label, row, search_box


IMAGE_DIR = Path(__file__).resolve().parent / "guide_images"


class Step(NamedTuple):
    title: str
    text: str
    image: str = ""


class Topic(NamedTuple):
    group: str
    glyph: str
    title: str
    subtitle: str
    destination: tuple[int, str]
    steps: tuple[Step, ...]

    def matches(self, query):
        fields = [self.group, self.title, self.subtitle, self.destination[1]]
        fields.extend(f"{step.title} {step.text}" for step in self.steps)
        text = " ".join(fields).casefold()
        return all(term in text for term in query.casefold().split())


TOPICS = {
    "start": Topic("快速上手", "bolt", "第一次使用", "从配置向导到打开应用", (0, "概览"), (
        Step("开始配置", "准备 Clash 订阅或家宽资料，在概览点「开始配置」。已有账号时，"
             "在「账号管理」点「添加账号」。", "welcome"),
        Step("填写账号信息", "输入本机使用的名称，选择默认入口。网页版需要 Chrome 或 Edge。"
             "这里无需输入网站密码。", "name"),
        Step("选择线路", "只有订阅就选「仅用订阅」。有家宽时，根据本机能否直连家宽代理，"
             "选择免前置或订阅前置。", "wizard"),
        Step("填写资料", "以订阅前置为例，点「导入订阅」，选择一个前置节点或保留自动选择。"
             "填好家宽资料。没有出口 IP 时，点「检测出口」，核对结果再填入。", "fields"),
        Step("确认保存", "核对账号和线路，点「保存并验证后打开」。选「仅保存」可稍后再连接。"
             "图中为只使用订阅的示例。", "review"),
        Step("打开应用", "在概览选择入口并点「打开」。出口验证通过后，在受管窗口登录，"
             "再点「登录核对」确认身份。", "overview"),
        Step("结束使用", "先保存工作，再停止线路。启用托盘运行后，关闭主窗口可能仍会保持在线，"
             "可从托盘选择「完全退出」。"),
    )),
    "account": Topic("快速上手", "user", "添加与切换账号", "默认应用、标签和到期提醒", (7, "账号管理"), (
        Step("按登录身份建档", "在「账号管理」点「添加账号」，为每个身份设置容易辨认的名称、默认入口和线路。"
             "本地档案无需填写网站密码。", "accounts"),
        Step("核对线路再切换", "先保存受管窗口中的工作，再选择目标账号。同一时间只能运行一套受管线路。"
             "切换时管理器会先关闭上一组受管窗口。"),
        Step("管理时间和标签", "可用标签分组，按服务记录用量重置时间和会员到期时间。"
             "这些时间需要手动更新，管理器不会读取官网账单或自动续费。"),
    )),
    "routes": Topic("网络配置", "route", "选择线路", "三种连接方式与出口核验", (5, "我的线路"), (
        Step("先看线路图", "在「我的线路」从左到右查看流量经过的节点。图中先经过订阅前置，再经家宽出口联网。", "routes"),
        Step("仅用订阅", "订阅节点就是最终出口。可填写预期 IPv4，留空时以本次连接两个探测点首次一致的"
             "结果为准。停线再启动，出口可能改变。"),
        Step("家宽免前置", "本机能直接连接家宽代理时使用。填写家宽接入资料和固定出口 IPv4，"
             "保存后将解除该账号的订阅绑定。"),
        Step("订阅前置 + 家宽", "先选订阅节点，再连家宽代理。可固定前置节点或自动选择。"
             "最终出口必须匹配家宽 IPv4，家宽失败时不会自动退回订阅或直连。"),
        Step("保存前再核对", "改成「仅用订阅」并保存会移除该账号的家宽资料。"
             "保存后核验出口，确认两个探测点均符合预期。历史通过记录仅代表当时的结果。"),
        Step("查看高级设置", "在「网络配置 → 高级设置」查看规则顺序、连接和运行日志。"
             "需要拦截域名时，先停线并核对当前账号，再添加规则。", "advanced"),
    )),
    "subscription": Topic("网络配置", "layers", "导入 Clash 订阅", "订阅链接、YAML 和节点测试", (6, "Clash 订阅"), (
        Step("自动发现本机订阅", "启动时自动读取本机 Clash Verge 的订阅缓存。同名订阅可按到期日期和流量区分。"
             "点击「扫描本机」重新读取，或点「导入订阅」选择 YAML 文件或 HTTPS 链接。", "nodes"),
        Step("确认下载方式", "链接默认经本机 HTTP 代理下载。仅在可以直连服务商时勾选「仅本次直接下载」。"
             "此时系统会解析域名，服务商能看到本机出口 IP。"),
        Step("确认账号再选节点", "搜索节点名称或编号，也可以按协议筛选。选定节点会影响当前账号，"
             "尚未建档时会预选给第一个账号。订阅详情显示可识别的条目数。", "subscription_details"),
        Step("节点暂不可用", "条目按原顺序列出。点击不兼容的节点会提示原因，保留当前选择。", "unavailable"),
        Step("测量节点延时", "停线后点「测延时」「测本订阅延时」或「测全部订阅」。计时包含代理隧道和 TLS 握手。"
             "同一订阅中相同线路只测一次，卡片显示最快成功值。双点核验另测账号整条线路，包含配置的家宽。"),
    )),
    "residential": Topic("网络配置", "home", "配置家宽代理", "代理地址、协议与固定出口", (11, "家宽代理"), (
        Step("确认接入方式", "向服务商确认代理地址、端口、协议和认证信息。"
             "代理接入地址与最终公网出口可能不同。", "residential"),
        Step("填写代理资料", "按服务商说明选择 HTTP、HTTPS 或 SOCKS5。四段资料本身不含协议信息。"
             "普通 HTTP 和 SOCKS5 不加密代理认证，服务商支持时优先使用 HTTPS。", "fields"),
        Step("决定是否使用前置", "本机可直连时选「家宽免前置」。需要先连接订阅节点时，"
             "选「订阅前置 + 家宽」并指定订阅。保存后检查出口是否与固定 IPv4 一致。"),
        Step("没有固定出口资料", "选好线路，填完代理资料后点「检测出口」。两个站点返回相同的公网 IPv4 时，"
             "可确认填入。本次实测无法保证长期固定。出口变化后需要重新核对。", "fields"),
        Step("复用已有家宽", "先停线，确认当前账号，再点「复用到当前账号」。此操作会复制家宽资料和预期出口，"
             "原账号保持不变。复用后请重新核验出口。"),
    )),
    "isolation": Topic("快速上手", "lock", "登录核对与隔离", "检查身份、目录和保护范围", (7, "账号管理"), (
        Step("核对实际登录身份", "在受管应用的个人菜单查看登录账号，再打开「登录核对」，"
             "确认一致后点「我已核对身份」。这是手动确认，管理器不会自动读取网页身份。", "login"),
        Step("换号后重新确认", "换窗口、换线或切换账号后重新核对。若在网页内直接换号，先撤销核对，"
             "再确认新身份。外部授权回调可能进入日常浏览器。"),
        Step("查看隔离详情", "在账号卡的「更多 → 隔离详情」查看资料目录。不同入口各自保存登录资料。"
             "移除档案仍会保留本机目录，彻底退出需在对应服务中注销登录。", "accounts"),
        Step("了解范围", "管理器只管理由它启动的窗口。日常浏览器、其他程序和系统网络仍按原设置运行。"
             "同一系统用户下的其他进程可能访问本机资料，请勿复制或分享登录目录。"),
    )),
    "claude": Topic("应用登录", "app", "Claude", "网页版与 Claude Desktop", (0, "概览"), (
        Step("选择入口", "在概览选中目标账号与 Claude。网页版可选 Chrome 或 Edge。"
             "使用 Claude Desktop 前，先保存工作并正常退出已有桌面实例。", "overview"),
        Step("检查桌面端", "启动前需通过发布者与独立目录检查。若桌面端不可用，"
             "到设置检测本机组件，也可改用网页版。"),
        Step("确认登录窗口", "网页登录时核对 claude.ai。邮件登录链接可能打开日常浏览器，"
             "请确认返回的窗口和邮箱，再完成「登录核对」。", "login"),
    )),
    "gemini": Topic("应用登录", "spark", "Gemini 与 Antigravity", "网页版与反重力桌面端", (0, "概览"), (
        Step("选择 Google 应用", "在概览选中账号。访问 Gemini 网页版可选 Chrome 或 Edge。"
             "使用反重力桌面端时，先退出已有 Antigravity 实例。", "gemini"),
        Step("完成授权", "网页版核对 gemini.google.com。桌面授权时核对浏览器中的 Google 账号，"
             "并确认授权返回了刚打开的 Antigravity 窗口。"),
        Step("分别确认身份", "网页和桌面端分开保存登录资料，请在各自的个人菜单核对身份。"
             "如桌面构建不兼容，可在设置查看检测结果。", "google_login"),
    )),
    "chatgpt": Topic("应用登录", "chat", "ChatGPT", "浏览器与桌面兼容性", (0, "概览"), (
        Step("选择窗口类型", "在概览选择账号与 ChatGPT。网页版可用 Chrome 或 Edge。"
             "Edge 应用模式沿用原独立窗口资料。桌面入口未通过隔离验证时停用，无需重新安装 Codex。", "chatgpt"),
        Step("登录并核对", "核对 chatgpt.com 和授权时所选账号，登录后查看个人菜单。"
             "回到管理器打开「登录核对」，确认实际身份。", "gpt_login"),
        Step("切换入口", "Edge、Chrome 和 Edge 应用模式各自保留登录资料。切换入口后"
             "可能需要重新登录，请重新核对账号。"),
    )),
    "checks": Topic("检测排错", "scan", "读懂环境检测", "出口、DNS、WebRTC 和 IPv6", (2, "环境检测"), (
        Step("选择受测窗口", "启动线路后运行环境检测。在「检测结果」选择要核对的窗口，在「判定标准与记录」"
             "填写该窗口实测结果。未测项留空，其他窗口的结果不能代填。", "checks"),
        Step("核对公网出口", "网站或应用出口需与本次核验的公网 IPv4 一致。「网站检测」只反映内嵌网页，"
             "检测站能看到线路出口和浏览器信息。", "sites"),
        Step("查看 DNS 路径", "递归 DNS 服务器地址可以与网页出口不同。DoH 解析成功后，"
             "仍需确认是否有查询意外直连运营商。无法核实时保留「未验证」。"),
        Step("检查 WebRTC", "出现其他公网 IP 时先停线排查。只有私网地址、mDNS、空值或报错，"
             "均应记为未验证。"),
        Step("检查公网 IPv6", "专用线路只使用 IPv4。出现公网 IPv6 时停线复核。"
             "仅在实际验证阻断后选择「已实测阻断」。"),
    )),
    "troubleshoot": Topic("检测排错", "gear", "连接失败怎么办", "内核、出口异常与退出重试", (9, "设置"), (
        Step("检查本机组件", "在设置中检测 Mihomo、浏览器和桌面应用。内核缺失或校验失败时，"
             "退出管理器后重新安装，或将完整 ZIP 解压到新的本地目录。", "settings"),
        Step("检查订阅与家宽", "停止线路，确认订阅有效、节点可用。家宽账号再核对协议、地址、"
             "端口、认证和前置节点，向服务商确认固定出口是否轮换。"),
        Step("重新核验出口", "两个探测点不一致或不符合预期时，先暂停登录。修正线路后重新核验，"
             "再到环境检测逐项检查。", "checks"),
        Step("无法启动或停止", "保存工作并正常退出已有客户端。浏览器无法启动时检查安装和目录权限。"
             "如提示进程尚未退出，按界面重试关闭，确认停线后再切换账号。"),
    )),
    "shop": Topic("第三方服务", "wallet", "访问与隐私", "本机直连与推荐关系", (8, "第三方服务"), (
        Step("核对访问范围", "进入「第三方服务」仅显示本地说明。选择网站后才通过本机网络直连，"
             "网站可见本机网络出口 IP。账号管理和线路功能无需使用第三方服务。", "services"),
        Step("了解推荐关系", "Aileader 入口使用固定邀请链接。从商店点击无参数、无片段的 Aileader 首页链接时，"
             "也会自动附加该邀请码。网站可关联注册来源，推荐方可能获益。商品、付款与售后由网站处理。"),
        Step("核对其他外链", "商店和 Aileader 之间可直接跳转。访问其他外链时先核对域名，"
             "不确定就点「取消」。下图使用示例域名。", "external"),
        Step("关闭网页", "点「返回原网站」关闭外链。点「返回服务页」关闭内嵌网页并返回本地说明。"),
    )),
}


if sys.platform == "darwin":
    TOPICS["start"] = TOPICS["start"]._replace(steps=TOPICS["start"].steps[:-1] + (
        Step("结束使用", "线路运行时关窗可能会驻留菜单栏。保存工作后，按 ⌘Q 或从菜单栏选择「完全退出」。"),
    ))
    for key, title, domain in (("claude", "Claude", "claude.ai"), ("gemini", "Gemini", "gemini.google.com")):
        TOPICS[key] = TOPICS[key]._replace(title=title, subtitle="在受管浏览器中登录", steps=(
            Step("选择入口", f"在概览选择账号和 {title}，用 Chrome 或 Edge 打开独立工作区。"),
            Step("核对身份", f"确认网站为 {domain}。" + ("使用 Google 授权时核对账号。" if key == "gemini" else "")
                 + "核对个人菜单中的账号，再完成「登录核对」。", "login"),
        ))
    checks = TOPICS["checks"].steps
    TOPICS["checks"] = TOPICS["checks"]._replace(steps=(checks[0],
        Step("核对公网出口", "在「网站检测」复制网址，粘贴到受管浏览器中。核对出口 IP 后回到「检测结果」，选择对应窗口记录样本。"),
        *checks[2:]))
    TOPICS["shop"] = TOPICS["shop"]._replace(subtitle="复制网址与推荐关系", steps=(
        Step("核对访问范围", "复制网址后请自行选择浏览器。网站能看到该浏览器的网络出口。"),
        TOPICS["shop"].steps[1]._replace(text="Aileader 链接包含固定邀请码，推荐方可能获益。交易与售后由第三方处理。"),
    ))


_STYLE = """
QPushButton#guideTile {
    background:white; border:1px solid #dfe5f2; border-radius:14px; padding:0; min-height:74px;
}
QPushButton#guideTile:hover {background:#f9faff; border-color:#abb9ef;}
QPushButton#guideTile:focus {border-color:#465eda;}
QPushButton#guideTile:pressed {background:#edf1ff;}
QLabel#guideMark {background:#edf0ff; border-radius:11px; color:#4157cc; font-weight:650;}
QPushButton#guideCategory {
    background:white; border:1px solid #d6deee; color:#465b7a; padding:1px 10px;
}
QPushButton#guideCategory:hover {background:#edf0fa;}
QPushButton#guideCategory:pressed {background:#d6dff8;}
QPushButton#guideCategory:checked {background:#e6ebff; border-color:#b6c3eb; color:#364ebd; font-weight:650;}
QPushButton#guideCategory:focus {border-color:#788acf;}
QScrollArea#guideBody, QWidget#guideSteps {background:transparent; border:0;}
QPushButton#guideImage {
    background:#f3f5fb; padding:0; border:1px solid #dfe5f2; border-radius:12px;
    min-height:324px; max-height:324px;
}
QPushButton#guideImage:hover, QPushButton#guideImage:focus {border-color:#465eda;}
"""


def _mark(glyph):
    ink, tint = {
        "claude": ("#bb512d","#fff0e5"), "chat": ("#10756d","#e2f7ef"),
        "gemini": ("#6e52c4","#f0ecff"), "wallet": ("#a95f23","#fff3dd"),
        "shield": ("#128474","#e1f7f1"), "lock": ("#7851b5","#f0ebff"),
        "user": ("#8051c7","#f2ecff"), "scan": ("#0c807a","#e0f6f4"),
        "home": ("#aa5a27","#fff2e4"), "bolt": ("#ad5a1c","#fff1dc"),
    }.get(glyph, ("#4956cf","#edf0ff"))
    mark = icon_label(glyph, ink, 21)
    mark.setStyleSheet(f"QLabel#guideMark {{background:{tint};border-radius:12px;}}")
    mark.setObjectName("guideMark")
    mark.setFixedSize(40, 40)
    mark.setAlignment(Qt.AlignCenter)
    return mark


class _Tile(QPushButton):
    def sizeHint(self):
        return self.layout().sizeHint() if self.layout() else super().sizeHint()

    def minimumSizeHint(self):
        return self.sizeHint()


def _tile(topic):
    tile = _Tile()
    tile.setCursor(Qt.PointingHandCursor)
    tile.setObjectName("guideTile")
    tile.setAccessibleName(topic.title)
    tile.setAccessibleDescription(topic.subtitle)
    tile.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
    tile.setMaximumHeight(124)
    line = QHBoxLayout(tile)
    line.setContentsMargins(12, 13, 10, 13)
    line.setSpacing(7)
    line.addWidget(_mark(topic.glyph))
    text = QVBoxLayout()
    text.setSpacing(3)
    text.addWidget(label(topic.title, "section"))
    text.addWidget(label(topic.subtitle, "sub"))
    line.addLayout(text, 1)
    line.addWidget(icon_label("forward", "#8592ac", 16))
    for child in tile.findChildren(QLabel):
        child.setAttribute(Qt.WA_TransparentForMouseEvents)
    return tile


class _Index(QWidget):
    def __init__(self, search, show_topic):
        super().__init__()
        self.setStyleSheet(_STYLE)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(15)
        self.search = search
        self.categories = QButtonGroup(self)
        tabs = QHBoxLayout()
        tabs.setSpacing(4)
        for name in ("全部", *dict.fromkeys(t.group for t in TOPICS.values())):
            tab = button(name)
            tab.setObjectName("guideCategory")
            tab.setCheckable(True)
            self.categories.addButton(tab)
            tabs.addWidget(tab)
            tab.setChecked(name == "全部")
        tabs.addStretch()
        layout.addLayout(tabs)
        self.grid = QGridLayout()
        self.grid.setSpacing(12)
        for col in range(2):
            self.grid.setColumnStretch(col, 1)
        layout.addLayout(self.grid)
        self.tiles = {}
        for key, topic in TOPICS.items():
            tile = _tile(topic)
            tile.setProperty("topic", key)
            tile.clicked.connect(lambda checked=False, k=key: show_topic(k))
            self.tiles[key] = tile
        self.empty = label("没有找到相关教程。请更换关键词或选择「全部」。", "sub")
        self.empty.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.empty)
        layout.addStretch(0)
        self.categories.buttonClicked.connect(self.refresh)
        search.textChanged.connect(self.refresh)
        self.refresh()

    def refresh(self):
        category = self.categories.checkedButton().text()
        count = 0
        for key, topic in TOPICS.items():
            tile = self.tiles[key]
            self.grid.removeWidget(tile)
            show = (category == "全部" or topic.group == category) and topic.matches(self.search.text())
            if show:
                self.grid.addWidget(tile, count // 2, count % 2)
                count += 1
            tile.setVisible(show)
        self.empty.setVisible(not count)
        # Expand the full directory, but keep short search results at the top.
        self.layout().setStretch(1, 1 if count >= 9 else 0)
        self.layout().setStretch(3, 0 if count >= 9 else 1)


# The emphasis is drawn on top of the thumbnail only. Zoom always uses the raw grab.
# Rectangles use pixels of the default captures produced by scripts/capture_guide.py.
_HINTS = {
    "welcome": (237, 233, 122, 54),
    "name": (111, 182, 474, 105),
    "wizard": (39, 271, 544, 84),
    "fields": (482, 529, 93, 48),
    "review": (379, 475, 228, 52),
    "accounts": (696, 15, 111, 51),
    "gemini": (822, 294, 307, 126),
    "chatgpt": (208, 294, 304, 126),
    "overview": (515, 294, 305, 126),
    "routes": (226, 166, 878, 91),
    "nodes": (211, 119, 910, 172),
    "checks": (986, 132, 125, 46),
    "external": (388, 267, 90, 50),
}


class _Preview(QPushButton):
    def __init__(self, image, step):
        super().__init__()
        self.image = image
        self.title = step.title
        self.hint = _HINTS.get(step.image)
        if step.title == "打开应用":
            self.hint = (207, 294, 923, 126)
        elif step.title == "查看隔离详情":
            self.hint = (309, 470, 59, 46)
        elif step.title == "填写代理资料":
            self.hint = (37, 335, 547, 255)
        self.setObjectName("guideImage")
        self.setAccessibleName("放大查看 · " + self.title)
        self.setToolTip("点击查看原图")
        self.setCursor(Qt.PointingHandCursor)
        self.setIcon(QIcon(image))
        self.setAutoDefault(False)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.clicked.connect(self.enlarge)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.setIconSize(self.image.size().scaled(self.width() - 14, self.height() - 14, Qt.KeepAspectRatio))

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.hint:
            return
        size = self.iconSize()
        x, y, width, height = self.hint
        sx, sy = size.width()/self.image.width(), size.height()/self.image.height()
        marker = QRectF((self.width()-size.width())/2 + sx*x, (self.height()-size.height())/2 + sy*y,
                        width*sx, height*sy)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor("#f47636"), 2))
        painter.drawRoundedRect(marker, 5, 5)
        painter.end()

    def enlarge(self):
        viewer = QDialog(self.window())
        viewer.setAttribute(Qt.WA_DeleteOnClose)
        viewer.setObjectName("guideZoom")
        viewer.setWindowTitle(self.title)
        layout = QVBoxLayout(viewer)
        area = QScrollArea()
        area.setAlignment(Qt.AlignCenter)
        area.setFrameShape(QFrame.NoFrame)
        picture = QLabel()
        picture.setPixmap(self.image)
        picture.setAccessibleName(self.title)
        area.setWidget(picture)
        layout.addWidget(area)
        layout.addLayout(row(None, button("返回教程", fn=viewer.reject, ic="back")))
        screen = viewer.screen().availableGeometry()
        viewer.resize(min(self.image.width() + 48, screen.width() - 50),
                      min(self.image.height() + 96, screen.height() - 70))
        viewer.open()


def _details(parent, topic, from_form):
    dialog = QDialog(parent)
    dialog.setObjectName("guideDetail")
    dialog.setAttribute(Qt.WA_DeleteOnClose)
    dialog.setWindowTitle("使用教程 · " + topic.title)
    dialog.setStyleSheet(_STYLE)
    screen = dialog.screen().availableGeometry()
    dialog.resize(min(730, screen.width() - 48), min(700, screen.height() - 80))
    outer = QVBoxLayout(dialog)
    outer.setContentsMargins(20, 18, 20, 16)
    outer.setSpacing(14)
    outer.addLayout(row(_mark(topic.glyph), label(topic.title, "section"), None, label(topic.group, "sub")))
    body = QScrollArea()
    body.setObjectName("guideBody")
    body.setWidgetResizable(True)
    steps = QWidget()
    steps.setObjectName("guideSteps")
    column = QVBoxLayout(steps)
    column.setContentsMargins(0, 0, 5, 0)
    column.setSpacing(12)
    for number, step in enumerate(topic.steps, 1):
        panel, content = card(9)
        index = label(str(number))
        index.setObjectName("guideMark")
        index.setFixedSize(24, 24)
        index.setAlignment(Qt.AlignCenter)
        content.addLayout(row(index, label(step.title, "section"), None))
        description = label(step.text)
        description.setWordWrap(True)
        description.setTextInteractionFlags(Qt.TextSelectableByMouse)
        content.addWidget(description)
        if step.image:
            image = QPixmap(str(IMAGE_DIR / (step.image + ".png")))
            if not image.isNull():
                content.addWidget(_Preview(image, step))
                content.addWidget(label("实际界面 · 演示数据 · 点击放大", "sub"), 0, Qt.AlignCenter)
            else:
                content.addWidget(label("截图不可用，可按文字步骤操作。", "sub"))
        column.addWidget(panel)
    column.addStretch()
    body.setWidget(steps)
    outer.addWidget(body, 1)
    back = button("返回配置" if from_form else "返回", fn=dialog.reject, ic="back")
    back.setDefault(True)
    footer = row(back, None)
    if not from_form:
        # Only an explicit click opens a destination, including the direct third-party page.
        target = button("前往" + topic.destination[1], "primary", dialog.accept, "arrow")
        target.setObjectName("guideDestination")
        target.setAutoDefault(False)
        footer.addWidget(target)
    outer.addLayout(footer)
    return dialog


class GuideMixin:
    def tutorial(self):
        search = search_box()
        search.setObjectName("guideSearch")
        search.setAccessibleName("搜索教程")
        search.setPlaceholderText("搜索教程或问题")
        search.setMinimumWidth(172)
        self.heading("使用教程", search)
        self.layout.addWidget(_Index(search, self.open_guide), 1)

    def open_guide(self, key="start", *, parent=None):
        topic = TOPICS[key]
        from_form = parent is not None and parent is not self
        dialog = _details(parent if from_form else self, topic, from_form)
        if not from_form:
            dialog.accepted.connect(lambda: self.goto(topic.destination[0]))
        dialog.open()
        return dialog
