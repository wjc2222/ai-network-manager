"""Host a single isolated Qt renderer in the manager's right pane."""
import sys
import time
from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment, Qt, QTimer
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QVBoxLayout

from .inline_job import JOB_ENV, OWNER_ENV, InlineJob, owner_key
from .theme import Choice, button, card, divider, icon_label, label, row
from .webcheck import INLINE_SITES, _DIRECT_SITE, _SERVICE_ENV, _STORE


class InlineHost(QFrame):
    def __init__(self, index, port, parent, *, guest=None, current=None):
        super().__init__(parent)
        self.current = current
        self.index, self.port = index, port
        self.guest = guest
        self.service = index == _DIRECT_SITE and guest is None
        self.entry = None
        self.setObjectName("inlineHost")
        self.setAttribute(Qt.WA_NativeWindow)
        self.setMinimumHeight(300)
        self.notice = label("正在打开网页…", "sub")
        self.notice.setAlignment(Qt.AlignCenter)
        QVBoxLayout(self).addWidget(self.notice)
        self.proc = QProcess(self)
        self._job = None
        self.proc.setStandardOutputFile(QProcess.nullDevice())
        self.proc.setStandardErrorFile(QProcess.nullDevice())
        self.proc.errorOccurred.connect(self.failed)
        self.proc.finished.connect(self.failed)
        self.closed = False
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.start)
        if not self.service:
            self.timer.start(0)

    def choose_service(self, entry):
        if (not self.service or self.entry or self.closed or entry not in ("home", "relay")
                or (self.current is not None and not self.current())):
            return False
        self.entry = entry
        self.timer.start(0)
        return True

    def failed(self, *_):
        if not self.closed:
            self.notice.setText("网页已停止，请刷新重试。")

    def start(self):
        if self.closed or self.proc.state() != QProcess.NotRunning:
            return
        if self.service and self.entry is None:
            return
        if self.current is not None and not self.current():
            self.notice.setText("线路已变化，请返回检测。")
            return
        if QApplication.platformName() != "windows":
            self.notice.setText("内嵌网页需要 Windows 桌面。")
            return
        prefix = [] if getattr(sys, "frozen", False) else ["-B", str(Path(__file__).resolve().parents[1] / "main.py")]
        self.notice.setText("正在打开网页…")
        try:
            # A crashed launcher may have left Chromium or a guest running.
            if not self._finish_job():
                self.notice.setText("上次网页尚未退出，请稍后刷新。")
                return
            env = QProcessEnvironment.systemEnvironment()
            env.remove("AINET_INLINE_DESTINATION")
            env.remove(_SERVICE_ENV)
            if self.service:
                env.insert(_SERVICE_ENV, self.entry)
            env.remove(OWNER_ENV)
            if self.index != _DIRECT_SITE:
                from . import checks
                owner = checks._owner(self.port)
                if self.closed or (self.current is not None and not self.current()):
                    self.notice.setText("线路已变化，请返回检测。")
                    return
                env.insert(OWNER_ENV, owner_key(owner))
            if self.guest is not None:
                # Never put the requested URL in the process command line.
                env.insert("AINET_INLINE_DESTINATION", bytes(self.guest.toEncoded()).decode("ascii"))
                args = ["--inline-link", str(int(self.winId()))]
            else:
                args = ["--inline-site", str(self.port), str(self.index), str(int(self.winId()))]
            self._job = InlineJob()
            env.insert(JOB_ENV, self._job.name)
            self.proc.setProcessEnvironment(env)
            self.proc.start(sys.executable, prefix + args)
        except Exception:
            self.failed()

    def _finish_job(self):
        if self._job is not None:
            if not self._job.finish():
                return False
            self._job = None
        return True

    def command(self, cmd):
        if self.closed or (self.current is not None and not self.current()):
            return
        if self.service:
            if self.entry is None:
                return
            if cmd in (b"home", b"relay"):
                self.entry = cmd.decode("ascii")
        if self.proc.state() == QProcess.Running:
            self.proc.write(cmd + b"\n")
        elif cmd == b"refresh" or (self.service and cmd in (b"home", b"relay")):
            self.start()

    def shutdown(self) -> bool:
        # closed blocks queued starts and commands. Confirm the whole process tree.
        self.closed = True
        self.current = None
        try:
            self.timer.stop()
            self.hide()
            self._stop_renderer()
            return self.proc.state() == QProcess.NotRunning and self._finish_job()
        except Exception:
            return False

    def _stop_renderer(self):
        if self.proc.state() != QProcess.NotRunning:
            self.proc.write(b"close\n")
            # A native child can send synchronous Win32 messages to this
            # HWND during teardown. Service those without reentering Qt slots.
            import ctypes
            from ctypes import wintypes
            msg = wintypes.MSG()
            until = time.monotonic() + (0.75 if self.guest else 1.8)
            while self.proc.state() != QProcess.NotRunning and time.monotonic() < until:
                if sys.platform == 'win32':
                    ctypes.windll.user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
                self.proc.waitForFinished(20)
            if self.proc.state() != QProcess.NotRunning:
                self.proc.kill()
                self.proc.waitForFinished(1200)


def _confirmed_exit(host):
    try:
        return host.shutdown() is True
    except Exception:
        return False


class LinkedSite(QFrame):
    """Keep the shop's page alive underneath one optional, isolated external site."""
    def __init__(self, stack, view):
        super().__init__()
        self.stack, self.view = stack, view
        self.host = self.link = None
        self.setObjectName("linkedSite")
        self.setStyleSheet("""
            QFrame#linkedSite {background:#f6f7fa;}
            QFrame#linkCard {background:white;border:1px solid #dfe4ec;border-radius:15px;}
            QLabel[kind="section"] {color:#192236;font-size:17px;font-weight:600;}
            QLabel {color:#34425b; font-size:13px;}
            QPushButton {color:#415071; font-size:13px; background:#f2f4f9;
                border:1px solid #cdd8eb; border-radius:8px; padding:7px 14px;}
            QPushButton:hover {background:#e8edfc;border-color:#a6b6df;}
            QPushButton:pressed {background:#dce5fa;border-color:#97aadb;}
            QPushButton:focus {border-color:#526bc5;}
            QPushButton[kind="primary"] {background:#495cbb;border-color:#38499c;color:white;}
            QPushButton[kind="primary"]:hover {background:#394fc5;border-color:#3046b2;}
            QPushButton[kind="primary"]:pressed {background:#32418c;border-color:#283a8c;}
            QPushButton[kind="primary"]:focus {border-color:#182e85;}
        """)
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(12, 8, 12, 8)
        self.prompt = QFrame()
        self.prompt.setObjectName("linkCard")
        self.prompt.setFixedWidth(384)
        body = QVBoxLayout(self.prompt)
        body.setContentsMargins(22, 22, 22, 20)
        body.setSpacing(15)
        body.addLayout(row(icon_label("globe", "#495cbb"), label("打开外部网站", "section"), None))
        self.address = label()
        self.address.setWordWrap(True)
        body.addWidget(self.address)
        self.enter = button("在此打开", "primary", self.open_link)
        self.back = button("取消", "secondary", self.dismiss)
        body.addLayout(row(None, self.back, self.enter))
        self.box.addWidget(self.prompt, 1, Qt.AlignCenter)
        self.destination = label()
        self.destination.setWordWrap(True)
        self.return_button = button("返回原网站", "secondary", self.dismiss, "back")
        self.box.addLayout(row(self.destination, None, self.return_button))
        self.destination.hide()
        self.return_button.hide()
        stack.addWidget(self)

    def offer(self, url):
        from .webcheck import _public_link
        if self.host or self.stack.currentWidget() is not self.view or not _public_link(url):
            return
        self.link = url
        host = bytes(url.toAce(url.host())).decode("ascii")
        self.domain = "\u200b".join(host[i:i+24] for i in range(0, len(host), 24))
        self.address.setText(self.domain + "\n\n将通过本机网络在独立无痕页面中打开。")
        self.stack.setCurrentWidget(self)
        self.back.setFocus()

    def open_link(self):
        if self.host or not self.link:
            return
        self.prompt.hide()
        self.destination.setText(self.domain)
        self.destination.show()
        self.return_button.show()
        self.host = InlineHost(_DIRECT_SITE, 0, self, guest=self.link)
        self.box.addWidget(self.host, 1)

    def dismiss(self) -> bool:
        if self.host:
            if not _confirmed_exit(self.host):
                self.destination.setText("外部网页尚未退出，请再次点击返回。")
                return False
            self.box.removeWidget(self.host)
            self.host.deleteLater()
        self.host = self.link = None
        self.address.clear()
        self.destination.clear()
        self.destination.hide()
        self.return_button.hide()
        self.prompt.show()
        self.stack.setCurrentWidget(self.view)
        self.view.setFocus()
        return True

    def handle(self, cmd):
        if self.link is None:
            return False
        if cmd in (b"refresh", b"forward") and self.host:
            self.host.command(cmd)
        elif cmd == b"forward":
            return True
        elif not self.dismiss():
            return True
        return cmd not in (b"home", b"relay")


def _service_start(choose):
    """Native landing page. It does not start a renderer or contact either site."""
    panel = QFrame()
    panel.setObjectName("serviceStart")
    body = QVBoxLayout(panel)
    body.setContentsMargins(8, 6, 8, 6)
    body.setSpacing(18)
    body.addLayout(row(label("第三方服务", "title"), None))
    info, notes = card(14)
    mac = sys.platform == "darwin"
    notes.addLayout(row(icon_label("globe", "#4659c5", 21), label("复制服务链接" if mac else "本机直连", "section"), None))
    network = label("Mac 版仅复制网址。自行粘贴到浏览器后，网站将看到该浏览器使用的出口 IP。"
                    if mac else "这些网站通过本机网络访问，可看到本机出口 IP。账号的专用线路不适用于此处。")
    network.setWordWrap(True)
    notes.addWidget(network)
    notes.addWidget(divider())
    for title, text in (
        ("第三方交易", "商品、付款与售后由网站处理。使用管理器无需注册或购买。"),
        ("推荐关系", "Aileader 链接包含固定邀请码，网站可关联注册来源，推荐方可能获益。" if mac else
                 "打开 Aileader 或从商店点击它的首页链接时，会自动附加固定邀请码。"
                 "网站可关联注册来源，推荐方可能获益。"),
    ):
        line = QHBoxLayout()
        line.setSpacing(16)
        caption = label(title, "value")
        caption.setFixedWidth(caption.fontMetrics().horizontalAdvance("第三方交易") + 10)
        line.addWidget(caption, 0, Qt.AlignTop)
        detail = label(text)
        detail.setWordWrap(True)
        line.addWidget(detail, 1)
        notes.addLayout(line)
    body.addWidget(info)
    sites = QHBoxLayout()
    sites.setSpacing(16)
    for entry, title, subtitle, glyph, color, tint, caption in (
        ("home", "第三方商店", _STORE, "wallet", "#21776b", "#e4f5f1", "打开商店"),
        ("relay", "Aileader", "", "link", "#5856c6", "#efedff", "打开 Aileader"),
    ):
        tile, content = card(22)
        content.setContentsMargins(22, 24, 22, 22)
        mark = QFrame()
        mark.setStyleSheet(f"QFrame#serviceIcon {{background:{tint};border-radius:12px;}}")
        mark.setObjectName("serviceIcon")
        mark.setFixedSize(44, 44)
        QVBoxLayout(mark).addWidget(icon_label(glyph, color, 23), 0, Qt.AlignCenter)
        heading = row(mark)
        names = QVBoxLayout()
        names.setSpacing(3)
        names.addWidget(label(title, "section"))
        if subtitle:
            names.addWidget(label(subtitle, "sub"))
        heading.addLayout(names, 1)
        content.addLayout(heading)
        if mac:
            from .webcheck import _RELAY_ENTRY
            def copy_link(_, link=INLINE_SITES[_DIRECT_SITE][1] if entry=="home" else _RELAY_ENTRY, name=title):
                QApplication.clipboard().setText(link)
                status.setText(name + "链接已复制。请在浏览器中核对域名。")
            launch = button("复制网址", "secondary", copy_link, "copy")
        else:
            launch = button(caption, "secondary", lambda _, key=entry: choose(key), "open")
        launch.setAccessibleDescription(f"{title}，第三方交易。Aileader 邀请链接可能使推荐方获益。")
        content.addWidget(launch)
        sites.addWidget(tile, 1)
    body.addLayout(sites)
    status = label("复制网址不会打开网站。" if mac else "仅在你选择网站后联网。其他外部链接会先显示域名，确认后再打开。", "sub")
    body.addLayout(row(icon_label("lock", "#697690", 16), status, None))
    body.addStretch()
    return panel


class InlinePanels:
    inline_host = None
    inline_index = None

    def close_inline(self) -> bool:
        if self.inline_host is not None and not _confirmed_exit(self.inline_host):
            return False
        self.inline_host = self.inline_index = None
        return True

    def inline_key(self):
        if self.navindex == 8:
            return (_DIRECT_SITE, 0, self.state["selected"], None)
        if (self.navindex == 2 and type(self.inline_index) is int and 0 <= self.inline_index < _DIRECT_SITE
                and self.route_scope() and self.actual
                and self.session.is_verified(self.exit_generation, self.port)):
            return (self.inline_index, self.port, self.account_id, (self.route_token, self.exit_generation))
        return None

    def show_inline(self, index):
        if self.navindex != 2 or type(index) is not int or not 0 <= index < _DIRECT_SITE:
            return
        self.inline_index = index
        self.draw()

    def render_inline(self, key, parent):
        if self.inline_host is not None:
            return False
        index, port, _, _ = key
        direct = index == _DIRECT_SITE
        if sys.platform == "darwin" and direct:
            self.layout.addWidget(_service_start(None), 1)
            return True
        self.layout.setContentsMargins(18, 16, 18, 16)
        self.layout.setSpacing(12)
        host = self.inline_host = InlineHost(index, port, parent, current=lambda: self.inline_key()==key)
        host.key = key
        if direct:
            def choose(entry):
                if host.choose_service(entry):
                    landing.hide()
                    tools.show()
                    host.show()
                    go_back.setFocus()

            def return_to_services():
                if self.inline_host is host and self.ensure_inline_stopped():
                    self.goto(8)

            landing = _service_start(choose)
            self.layout.addWidget(landing, 1)
            go_back = button("返回服务页", "quiet", return_to_services, "home")
            head = row(go_back, label("本机直连", "flag"), None)
            head.addWidget(button("商店", "quiet", lambda: host.command(b"home"), "wallet"))
            head.addWidget(button("Aileader · 推荐", "quiet", lambda: host.command(b"relay"), "link"))
        else:
            select = Choice()
            for name, _ in INLINE_SITES[:_DIRECT_SITE]:
                select.addItem(name)
            select.setCurrentIndex(index)
            select.activated.connect(self.show_inline)
            head = row(button("返回检测", "quiet", lambda: self.goto(2), "back"), select,
                       label("专用线路", "flag"), None)
        head.addWidget(button("后退", "quiet", lambda: host.command(b"back"), "back"))
        head.addWidget(button("前进", "quiet", lambda: host.command(b"forward"), "next"))
        head.addWidget(button("刷新", "quiet", lambda: host.command(b"refresh"), "refresh"))
        tools = QFrame()
        tools.setObjectName("inlineTools")
        head.setSpacing(6)
        head.setContentsMargins(10, 8, 10, 8)
        tools.setLayout(head)
        self.layout.addWidget(tools)
        self.layout.addWidget(host, 1)
        if direct:
            tools.hide()
            host.hide()
        return True
