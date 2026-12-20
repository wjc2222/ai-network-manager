"""A process-local, off-the-record Qt WebEngine window for manual checks."""
from __future__ import annotations

import ipaddress
import os
import socket
from urllib.parse import urlsplit


def _owner(port, *, manager_pid=None):
    # The direct renderer has no proxy owner and needs no route engine.
    from .checks import _owner as check_owner
    return check_owner(port, manager_pid=manager_pid)


SITES = (
    ("IP Net Coffee", "https://ip.net.coffee/"),
    ("Claude 检测", "https://ip.net.coffee/claude"),
    ("Ping0", "https://ping0.cc/"),
    ("Fuck Claude", "https://fuck-claude.com/"),
)
INLINE_SITES = (*SITES, ("IPPure", "https://ippure.com/"),
                ("WebRTC", "https://browserleaks.com/webrtc"),
                ("第三方服务", "https://www.xiaoxiaoge19top.men/"))
_DIRECT_SITE = 6
_SERVICE_ENV = "AINET_INLINE_SERVICE"
_STORE = "www.xiaoxiaoge19top.men"
_RELAY = "aileader.work"
_RELAY_ENTRY = f"https://{_RELAY}/r/ob4df79btm"
_VERIFY_HOST = "challenges.cloudflare.com"
_DIRECT_HOSTS = frozenset((_STORE, _RELAY))


def _allowed(url, siteid, main):
    """Check Chromium/Qt's parsed URL, including canonicalized numeric IPs."""
    if type(siteid) is not int or not 0 <= siteid < len(SITES):
        return False
    if (not url.isValid() or url.scheme() not in (("https",) if main else ("https","wss"))
            or url.port(443) != 443 or not url.host() or "@" in url.authority()):
        return False
    host = url.host().lower().rstrip(".")
    if main:
        target = urlsplit(SITES[siteid][1])
        return url.host().lower() == target.hostname and (url.path() or "/").rstrip("/") == target.path.rstrip("/")
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return ("." in host and not host.endswith((".local", ".localdomain", ".localhost",
                ".lan", ".home.arpa", ".internal", ".onion")) and "%" not in host)
    addr = getattr(addr, "ipv4_mapped", None) or addr
    return addr.is_global and not addr.is_multicast and not addr.is_unspecified


def _inline_allowed(url, siteid, main, *, guest=None):
    if type(siteid) is not int or not 0 <= siteid < len(INLINE_SITES):
        return False
    if (not url.isValid() or url.scheme() not in (("https",) if main else ("https","wss"))
            or url.port(443) != 443 or not url.host() or "@" in url.authority()):
        return False
    host=url.host().lower()
    if siteid == _DIRECT_SITE:
        if guest and url.path().lower().rstrip("/") == "/api/auth/session":
            return False
        if not guest and not main and host == _VERIFY_HOST:
            return url.scheme() == "https" and url.path().startswith(
                ("/turnstile/", "/cdn-cgi/challenge-platform/"))
        return host == guest if guest else host in _DIRECT_HOSTS
    if main:
        target=urlsplit(INLINE_SITES[siteid][1]).hostname
        return host==target or (siteid in (2,3,4,5) and host=="www."+target)
    return _allowed(url,0,False)


def _store_relay_entry(origin, target):
    """Only the storefront's bare landing link starts a referral visit."""
    return (origin.host() == _STORE and target.host() == _RELAY
            and _inline_allowed(origin, _DIRECT_SITE, True)
            and _inline_allowed(target, _DIRECT_SITE, True)
            and target.path() in ("", "/") and not target.hasQuery() and not target.hasFragment())


def _direct_resource_origin(first_party, resource):
    if first_party.host() == resource.host():
        return True
    return (resource.host() == _VERIFY_HOST and first_party.host() == _RELAY
            and first_party.path().rstrip("/") == "/register"
            and _inline_allowed(first_party, _DIRECT_SITE, True))


def _public_link(url):
    """Never hand a page a local address, credentials, or an external protocol."""
    from .store import _host
    if (not _allowed(url, 0, False) or url.scheme() != "https"
            or len(url.toEncoded()) > 8192 or url.host().endswith(".")
            or url.path().lower().rstrip("/") == "/api/auth/session"):
        return False
    host = bytes(url.toAce(url.host())).decode("ascii").lower()
    try:
        return not host.rsplit(".", 1)[-1].isdigit() and _host(host) == host
    except ValueError:
        return False


def _clear_network_environment():
    # This is the dedicated child. Ignore inherited PAC, debugging, sandbox and
    # browser switches; never edit the manager's environment or global settings.
    for name in tuple(os.environ):
        if name.upper() in {"QTWEBENGINE_DISABLE_SANDBOX","QTWEBENGINE_REMOTE_DEBUGGING",
                            "NO_PROXY","HTTP_PROXY","HTTPS_PROXY","ALL_PROXY","FTP_PROXY",
                            "SOCKS_PROXY","WS_PROXY","WSS_PROXY","QTWEBENGINE_CHROMIUM_FLAGS","SSLKEYLOGFILE"}:
            os.environ.pop(name, None)


_COMMON_FLAGS = ("--disable-quic", "--disable-background-networking", "--disable-component-update",
                 "--disable-sync", "--disable-extensions", "--no-first-run", "--no-pings",
                 "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
                 "--disable-features=MediaRouter,OptimizationHints,AutofillServerCommunication,"
                 "PreconnectManagerDirectFastPath,Prerender2,SpeculationRulesPrefetchProxy")


def _configure(port):
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError
    _clear_network_environment()
    proxy = f"http://127.0.0.1:{port}"
    os.environ.update(HTTP_PROXY=proxy, HTTPS_PROXY=proxy, ALL_PROXY=proxy, NO_PROXY="")
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = " ".join((
        "--proxy-server="+proxy, "--proxy-bypass-list=<-loopback>",
        '"--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"',
        *_COMMON_FLAGS,
    ))


def _configure_direct(guest=None):
    _clear_network_environment()
    exclusions=", ".join("EXCLUDE "+h for h in sorted(_DIRECT_HOSTS | {_VERIFY_HOST}))
    rules="MAP * ~NOTFOUND, "+exclusions
    dns=rules
    if guest is not None:
        from .store import _ip
        if not _public_link(guest):
            raise ValueError("无效的外部链接")
        host = bytes(guest.toAce(guest.host())).decode("ascii")
        # This runs only in the disposable guest process after confirmation.
        # Validate every answer, then pin Chromium to one of them for this visit.
        answers = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        ips = [_ip(answer[4][0]) for answer in answers]
        if not ips:
            raise ValueError("站点解析失败")
        ip = next((p for p in ips if ":" not in p), f"[{ips[0]}]")
        rules = "MAP * ~NOTFOUND, EXCLUDE " + host
        dns = f"MAP {host} {ip}, MAP * ~NOTFOUND"
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"]=" ".join((
        "--no-proxy-server", '"--host-rules='+rules+'"',
        '"--host-resolver-rules='+dns+'"', *_COMMON_FLAGS))


def _web_widgets(app, siteid, win, allowed, *, shop=False):
    from PySide6.QtCore import Qt, QTimer, QUrl, Signal
    from PySide6.QtWebEngineCore import (QWebEnginePage, QWebEngineProfile, QWebEngineSettings,
                                         QWebEngineUrlRequestInterceptor, QWebEngineUrlRequestInfo)
    from PySide6.QtWebEngineWidgets import QWebEngineView

    direct = siteid == _DIRECT_SITE

    class Guard(QWebEngineUrlRequestInterceptor):
        def interceptRequest(self, info):
            k = QWebEngineUrlRequestInfo.ResourceType
            kind = info.resourceType()
            top = kind in (k.ResourceTypeMainFrame, k.ResourceTypeNavigationPreloadMainFrame)
            if (kind in (k.ResourceTypeServiceWorker, k.ResourceTypePrefetch,
                         k.ResourceTypePluginResource, k.ResourceTypeObject)
                    or (direct and not top and not _direct_resource_origin(info.firstPartyUrl(), info.requestUrl()))
                    or not allowed(info.requestUrl(), self.siteid, top)):
                info.block(True)

    class Page(QWebEnginePage):
        linkRequested = Signal(QUrl)

        rejected = False

        def open_in_place(self, origin, target):
            QTimer.singleShot(0, self, lambda: self.setUrl(target) if self.url() == origin else None)

        def acceptNavigationRequest(self, url, navtype, main):
            if main:
                self.rejected = False
            if allowed(url, guard.siteid, main):
                if (direct and main and navtype == self.NavigationType.NavigationTypeLinkClicked
                        and _store_relay_entry(self.url(), url)):
                    self.rejected = True
                    self.open_in_place(self.url(), QUrl(_RELAY_ENTRY))
                    return False
                return True
            if direct and main and allowed(self.url(), siteid, True):
                self.rejected = True
                if navtype == self.NavigationType.NavigationTypeLinkClicked and _public_link(url):
                    self.linkRequested.emit(url)
            return False

        def follow_link(self, request):
            # Qt owns the request for this signal only. Preserve the current
            # history by navigating the existing view after the callback.
            if not request.isUserInitiated() or not allowed(self.url(), siteid, True):
                return
            target, origin = QUrl(request.requestedUrl()), QUrl(self.url())
            if allowed(target, siteid, True):
                if _store_relay_entry(origin, target):
                    target = QUrl(_RELAY_ENTRY)
                self.open_in_place(origin, target)
            elif _public_link(target):
                self.linkRequested.emit(target)

        def createWindow(self, kind):
            return None

        def chooseFiles(self, *args):
            return []

        def javaScriptAlert(self, *args):
            pass

        def javaScriptConfirm(self, *args):
            return False

        def javaScriptPrompt(self, *args):
            return False, ""

        def javaScriptConsoleMessage(self, *args):
            pass

    profile = QWebEngineProfile(app)
    if not profile.isOffTheRecord():
        raise RuntimeError("无法建立无痕环境。")
    # Only the fixed storefront and relay share a process-local memory cache.
    # Guest and diagnostic pages retain their own no-cache profiles.
    cache = QWebEngineProfile.HttpCacheType
    profile.setHttpCacheType(cache.MemoryHttpCache if direct and shop else cache.NoCache)
    profile.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.NoPersistentCookies)
    profile.setPersistentPermissionsPolicy(QWebEngineProfile.PersistentPermissionsPolicy.AskEveryTime)
    profile.setPushServiceEnabled(False)
    profile.setSpellCheckEnabled(False)
    profile.downloadRequested.connect(lambda r: r.cancel())
    guard = Guard(profile)
    guard.siteid = siteid
    profile.setUrlRequestInterceptor(guard)
    settings = profile.settings()
    attr = QWebEngineSettings.WebAttribute
    for flag in (attr.JavascriptCanOpenWindows, attr.JavascriptCanAccessClipboard,
                 attr.JavascriptCanPaste, attr.LocalContentCanAccessRemoteUrls,
                 attr.LocalContentCanAccessFileUrls, attr.HyperlinkAuditingEnabled,
                 attr.PluginsEnabled, attr.FullScreenSupportEnabled, attr.ScreenCaptureEnabled,
                 attr.AllowRunningInsecureContent, attr.AllowGeolocationOnInsecureOrigins,
                 attr.AllowWindowActivationFromJavaScript, attr.DnsPrefetchEnabled, attr.PdfViewerEnabled,
                 attr.NavigateOnDropEnabled, attr.ErrorPageEnabled, attr.AutoLoadIconsForPage):
        settings.setAttribute(flag, False)
    settings.setAttribute(attr.WebRTCPublicInterfacesOnly, True)
    settings.setUnknownUrlSchemePolicy(QWebEngineSettings.UnknownUrlSchemePolicy.DisallowUnknownUrlSchemes)

    page = Page(profile, win)
    if direct:
        page.newWindowRequested.connect(page.follow_link)
    view = QWebEngineView(page, win)
    view.setContextMenuPolicy(Qt.NoContextMenu)
    view.setAcceptDrops(False)
    page.certificateError.connect(lambda err: err.rejectCertificate())
    page.permissionRequested.connect(lambda p: p.deny())
    page.fileSystemAccessRequested.connect(lambda r: r.reject())
    page.fullScreenRequested.connect(lambda r: r.reject())
    page.desktopMediaRequested.connect(lambda r: r.cancel())
    page.registerProtocolHandlerRequested.connect(lambda r: r.reject())
    page.selectClientCertificate.connect(lambda r: r.selectNone())
    page.webAuthUxRequested.connect(lambda r: r.cancel())
    page.authenticationRequired.connect(lambda *args: None)
    page.proxyAuthenticationRequired.connect(lambda *args: None)
    page.setAudioMuted(True)
    for name in ("OpenLinkInNewWindow","OpenLinkInNewTab","OpenLinkInNewBackgroundTab",
                 "DownloadLinkToDisk","DownloadImageToDisk","DownloadMediaToDisk",
                 "SavePage","ViewSource","InspectElement","Paste","PasteAndMatchStyle"):
        page.action(getattr(QWebEnginePage.WebAction, name)).setEnabled(False)

    return profile,guard,page,view


def _build(app, port, siteid, owner, manager_pid):
    from PySide6.QtCore import Qt, QTimer, QUrl
    from PySide6.QtWidgets import (QMainWindow, QFrame, QWidget, QVBoxLayout,
                                   QHBoxLayout, QStackedWidget, QButtonGroup)
    from .theme import brand, label, button

    win = QMainWindow()
    win.resize(1120, 820)
    win.setMinimumSize(760, 540)
    win.setWindowIcon(brand(48))
    win.setStyleSheet("""
        QMainWindow, QWidget#base { background: #f7f7f5; }
        QFrame#toolbar { background: #fff; border-bottom: 1px solid #e6e5e1; }
        QLabel { color: #262725; font-size: 13px; }
        QLabel[kind="section"] { font-size: 17px; font-weight: 700; }
        QLabel[kind="sub"] { color: #6a6b69; font-size: 12px; }
        QPushButton { padding: 8px 14px; border: 1px solid #cdd8eb; border-radius: 7px;
                      background: white; color: #282927; font-size: 13px; }
        QPushButton:hover { background: #f2f5ff; border-color: #a6b6df; }
        QPushButton:pressed { background: #dce5fa; border-color: #97aadb; }
        QPushButton:checked { color: white; background: #2d2e2b; border-color: #161714; }
        QPushButton:checked:hover { background: #3e4042; }
        QPushButton:checked:pressed { background: #202122; }
        QPushButton:focus { border-color: #526bc5; }
    """)
    base = QWidget()
    base.setObjectName("base")
    win.setCentralWidget(base)
    layout = QVBoxLayout(base)
    layout.setContentsMargins(0,0,0,0)
    layout.setSpacing(0)
    bar = QFrame()
    bar.setObjectName("toolbar")
    layout.addWidget(bar)
    toolbar = QVBoxLayout(bar)
    toolbar.setContentsMargins(18,14,18,12)
    toolbar.setSpacing(9)
    tabs = QHBoxLayout()
    tabs.setSpacing(7)
    toolbar.addLayout(tabs)
    tabs.addWidget(label("环境检测","section"))
    tabs.addSpacing(10)
    group = QButtonGroup(win)
    for ix, (name, _) in enumerate(SITES):
        tab = button(name)
        tab.setCheckable(True)
        group.addButton(tab, ix)
        tabs.addWidget(tab)
    tabs.addStretch()
    retry = button("刷新")
    tabs.addWidget(retry)
    line = QHBoxLayout()
    address = label("","sub")
    state = label("","sub")
    line.addWidget(address)
    line.addStretch()
    line.addWidget(state)
    toolbar.addLayout(line)
    stack = QStackedWidget()
    layout.addWidget(stack,1)
    notice = label("正在加载…","section")
    notice.setAlignment(Qt.AlignCenter)
    notice.setWordWrap(True)
    stack.addWidget(notice)
    profile,guard,page,view=_web_widgets(app,siteid,win,_allowed)
    stack.addWidget(view)
    footer = label("专用代理  ·  独立无痕窗口     第三方网页会获知线路出口。请勿输入账号或代理凭据，检测结果请自行核对。","sub")
    footer.setContentsMargins(18,10,18,10)
    footer.setWordWrap(True)
    layout.addWidget(footer)
    def status(text):
        state.setText(text)
        win.setWindowTitle(f"{SITES[guard.siteid][0]}  ·  {text}  |  环境检测")

    def check_owner():
        try:
            if _owner(port, manager_pid=manager_pid) == owner:
                return True
        except Exception:
            pass
        view.stop()
        win.close()
        app.exit(4)
        return False

    def show_site(index):
        if not check_owner():
            return
        view.stop()
        guard.siteid = index
        group.button(index).setChecked(True)
        target = SITES[index][1]
        address.setText(target)
        notice.setText("正在通过专用代理加载网页…")
        stack.setCurrentWidget(notice)
        status("正在加载")
        view.setUrl(QUrl(target))

    def complete(ok):
        if ok and _allowed(page.url(),guard.siteid,True):
            stack.setCurrentWidget(view)
            status("网页已加载，结果待核对")
        elif not page.isLoading():
            stack.setCurrentWidget(notice)
            notice.setText("网页未能加载，请检查线路或切换检测站点。")
            status("加载失败，未验证")

    group.idClicked.connect(show_site)
    retry.clicked.connect(lambda: show_site(guard.siteid))
    page.loadFinished.connect(complete)
    page.loadStarted.connect(lambda:status("正在加载"))
    page.renderProcessTerminated.connect(lambda *_:complete(False))
    timer = QTimer(win)
    timer.timeout.connect(check_owner)
    timer.start(1800)
    win._check_widgets = (profile, guard, page, view, group, timer)
    win.show()
    QTimer.singleShot(0, lambda:show_site(siteid))
    return win


def run_webcheck(port, siteid):
    """Only call from the separate --web-check process, before QApplication."""
    if type(siteid) is not int or not 0 <= siteid < len(SITES):
        return 2
    from PySide6.QtCore import QCoreApplication, Qt
    if QCoreApplication.instance() is not None:
        return 2
    manager_pid = os.getppid()
    try:
        owner = _owner(port, manager_pid=manager_pid)
        _configure(port)
    except Exception:
        return 3
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    from PySide6.QtNetwork import QNetworkProxy, QNetworkProxyFactory
    from PySide6.QtWidgets import QApplication
    from PySide6.QtWebEngineWidgets import QWebEngineView  # initialize before constructing QApplication
    from .theme import init_fonts
    import shiboken6
    app = QApplication(["AINetworkCheck"])
    from . import APP_NAME
    app.setApplicationName(APP_NAME+" · 环境检测")
    QNetworkProxyFactory.setUseSystemConfiguration(False)
    QNetworkProxy.setApplicationProxy(QNetworkProxy(QNetworkProxy.ProxyType.HttpProxy, "127.0.0.1", port))
    init_fonts(app)
    win = _build(app, port, siteid, owner, manager_pid)
    profile = win._check_widgets[0]
    try:
        return app.exec()
    finally:
        if shiboken6.isValid(win):
            shiboken6.delete(win)
        if shiboken6.isValid(profile):
            shiboken6.delete(profile)


def _parent_window(host, manager_pid):
    """A handle from another program is never an embedding target."""
    if os.name!="nt" or type(host) is not int or not 0<host<2**64:
        return False
    import win32gui, win32process
    try:
        return bool(win32gui.IsWindow(host) and
                    win32process.GetWindowThreadProcessId(host)[1] == manager_pid)
    except Exception:
        return False


def _embed_window(win, host, manager_pid):
    from PySide6.QtGui import QWindow
    import win32con as c, win32gui as g
    if not _parent_window(host,manager_pid):
        raise RuntimeError("宿主窗口已关闭。")
    child=int(win.winId())  # Force native creation while the widget is hidden.
    foreign=QWindow.fromWinId(host)
    if foreign is None:
        raise RuntimeError("无法取得宿主窗口。")
    win.windowHandle().setParent(foreign)  # Also give Qt the correct native ancestry.
    style=g.GetWindowLong(child,c.GWL_STYLE)
    style=(style & ~(c.WS_POPUP|c.WS_CAPTION|c.WS_THICKFRAME|c.WS_SYSMENU|
                     c.WS_MINIMIZEBOX|c.WS_MAXIMIZEBOX)) | c.WS_CHILD | c.WS_CLIPCHILDREN
    g.SetWindowLong(child,c.GWL_STYLE,style)
    g.SetParent(child,host)
    last=None

    def fit():
        nonlocal last
        if (not _parent_window(host,manager_pid) or not g.IsWindow(child)
                or g.GetParent(child)!=host or not (g.GetWindowLong(child,c.GWL_STYLE)&c.WS_CHILD)):
            return False
        x,y,r,b=g.GetClientRect(host)
        size=(max(1,r-x),max(1,b-y))
        # Qt can restore its pre-show/default geometry after we parent the
        # native surface, even when the host has not resized.
        local=g.GetClientRect(child)
        if (last!=size or (local[2]-local[0],local[3]-local[1])!=size or
                g.ClientToScreen(child,(0,0))!=g.ClientToScreen(host,(0,0))):
            g.SetWindowPos(child,0,0,0,*size,c.SWP_NOZORDER|c.SWP_NOACTIVATE|c.SWP_FRAMECHANGED)
            last=size
        return True

    if not fit():
        raise RuntimeError("嵌入窗口未能绑定。")
    return foreign, fit


def _split_commands(pending, data):
    """Small fixed command vocabulary; never interpret user-provided URLs or code."""
    buf=pending+data
    lines,rest=buf.rsplit(b"\n",1) if b"\n" in buf else (b"",buf)
    return [c for line in lines.split(b"\n") if (c:=line.rstrip(b"\r")) in
            (b"refresh",b"back",b"forward",b"home",b"relay",b"close")], (rest if len(rest)<=16 else b"\xff"*17)


def _command_reader():
    # QProcess supplies a Windows pipe even for a windowed EXE whose Python
    # sys.stdin may be None. Never block the UI waiting for a complete line.
    import win32api, win32file, win32pipe
    try:
        pipe=win32api.GetStdHandle(-10)  # STD_INPUT_HANDLE
        if not pipe or win32file.GetFileType(pipe)!=win32file.FILE_TYPE_PIPE:
            return lambda: []
    except Exception:
        return lambda: []
    pending=b""
    def poll():
        nonlocal pending
        try:
            avail=win32pipe.PeekNamedPipe(pipe,0)[1]
            if not avail:
                return []
            _,data=win32file.ReadFile(pipe,min(2048,avail))
            commands,pending=_split_commands(pending,data)
            return commands
        except Exception:
            return [b"close"]
    return poll


def _inline_arguments(port,siteid):
    return (type(siteid) is int and 0<=siteid<len(INLINE_SITES) and type(port) is int
            and (port==0 if siteid==_DIRECT_SITE else 1<=port<=65535))


def run_inline(port,siteid,host_hwnd, *, guest=None):
    """Dedicated embedded renderer. Only the fixed direct site accepts port 0."""
    if not _inline_arguments(port,siteid):
        return 2
    manager_pid=os.getppid()
    if not _parent_window(host_hwnd,manager_pid):
        return 2
    from PySide6.QtCore import QCoreApplication, Qt, QTimer, QUrl
    if QCoreApplication.instance() is not None:
        return 2
    direct=siteid==_DIRECT_SITE
    if guest is not None and (not direct or not _public_link(guest)):
        return 2
    from .inline_job import JOB_ENV, OWNER_ENV, join_job, owner_key
    job_name=os.environ.pop(JOB_ENV,None)
    expected=os.environ.pop(OWNER_ENV,None)
    entry=os.environ.pop(_SERVICE_ENV,None)
    shop = direct and guest is None
    try:
        # Standalone probes supply neither value. Managed diagnostic pages
        # must bind to both the private job and the original proxy process.
        if job_name is not None:
            join_job(job_name,manager_pid)
        if (expected is not None) != (job_name is not None and not direct):
            return 3
        # The parent sends only the selected button, never a configurable URL.
        if shop and entry not in ("home", "relay"):
            return 2
        if direct:
            _configure_direct(guest)
            owner=None
        else:
            owner=_owner(port,manager_pid=manager_pid)
            if expected is not None and owner_key(owner)!=expected:
                return 3
            _configure(port)
    except Exception:
        return 3
    # Chromium lazily adds its Qt Quick compositor on first navigation. A
    # top-level QWidget with a raster backing store would then destroy its
    # native HWND and briefly become an unparented window. Create the final
    # RHI-backed surface before binding the handle to the external host.
    os.environ["QT_WIDGETS_RHI"]="1"
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    from PySide6.QtNetwork import QNetworkProxy, QNetworkProxyFactory
    from PySide6.QtWidgets import QApplication, QLabel, QStackedLayout, QWidget
    from PySide6.QtWebEngineWidgets import QWebEngineView  # initialize before QApplication
    from .theme import init_fonts
    import shiboken6
    app=QApplication(["AIInlineSite"])
    QNetworkProxyFactory.setUseSystemConfiguration(False)
    proxy=(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy) if direct else
           QNetworkProxy(QNetworkProxy.ProxyType.HttpProxy,"127.0.0.1",port))
    QNetworkProxy.setApplicationProxy(proxy)
    init_fonts(app)
    win=QWidget(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
    win.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating,True)
    win.setWindowTitle(INLINE_SITES[siteid][0])
    profile=links=None
    try:
        layout=QStackedLayout(win)
        layout.setContentsMargins(0,0,0,0)
        note=QLabel("正在加载网页…",win)
        note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        note.setStyleSheet("background:#fafaf8;color:#4c514e;font-size:15px;")
        note.setWordWrap(True)
        layout.addWidget(note)
        def allowed(url, index, main):
            return _inline_allowed(url, index, main, guest=guest.host() if guest else None)
        profile,guard,page,view=_web_widgets(app,siteid,win,allowed,shop=shop)
        layout.addWidget(view)
        if shop:
            from .inline_panel import LinkedSite
            links = LinkedSite(layout,view)
            page.linkRequested.connect(links.offer)
        foreign,fit=_embed_window(win,host_hwnd,manager_pid)
        target=guest if guest is not None else QUrl(INLINE_SITES[siteid][1])
        if shop and entry == "relay":
            target=QUrl(_RELAY_ENTRY)
        poll=_command_reader()
        def message(text):
            if links and links.link is not None and not links.dismiss():
                return
            note.setText(text)
            layout.setCurrentWidget(note)
        def reveal(progress):
            # A hidden view cannot paint until every slow subresource finishes.
            # Keep the notice during connection setup and leave failures to complete().
            if (50 <= progress < 100 and layout.currentWidget() is note
                    and links.link is None and not page.rejected
                    and allowed(page.url(),siteid,True)):
                layout.setCurrentWidget(view)
        def complete(ok):
            # Qt also reports a failed load for a navigation we declined.
            # Don't cover a working document or an active link confirmation.
            if (links and links.link is not None) or (not ok and page.rejected):
                return
            if ok and allowed(page.url(),siteid,True):
                layout.setCurrentWidget(view)
            elif not page.isLoading():
                message("网页未能加载，请检查网络后刷新。")
        def allowed_route():
            if direct:
                return True
            try:
                return _owner(port,manager_pid=manager_pid)==owner
            except Exception:
                return False
        def quit_child(code):
            view.stop()
            win.hide()
            app.exit(code)
        def route_tick():
            if not allowed_route():
                quit_child(4)
        def tick():
            nonlocal target
            try:
                if not fit():
                    return quit_child(4)
                for cmd in poll():
                    if cmd==b"close":
                        return quit_child(0)
                    if not allowed_route():
                        return quit_child(4)
                    if links and links.handle(cmd):
                        continue
                    if cmd in (b"home", b"relay") and links:
                        target=QUrl(_RELAY_ENTRY if cmd==b"relay" else INLINE_SITES[siteid][1])
                        view.setUrl(target)
                    elif cmd==b"back":
                        if page.history().canGoBack():view.back()
                    elif cmd==b"forward":
                        if page.history().canGoForward():view.forward()
                    elif cmd==b"refresh":
                        if allowed(page.url(),siteid,True):
                            view.reload()
                        else:
                            view.setUrl(target)
            except Exception:
                quit_child(4)
        if shop:
            page.loadProgress.connect(reveal)
        page.loadFinished.connect(complete)
        page.renderProcessTerminated.connect(lambda *_:message("网页进程已停止，请刷新。"))
        fast=QTimer(win)
        fast.timeout.connect(tick)
        fast.start(50 if shop else 180)
        guard_timer=QTimer(win)
        guard_timer.timeout.connect(route_tick)
        if not direct:
            guard_timer.start(1000)
        if not fit() or not allowed_route():
            return 4
        win.show()
        if not fit():
            win.hide()
            return 4
        view.setUrl(target)
        return app.exec()
    except Exception:
        return 3
    finally:
        if links and links.host:
            links.host.shutdown()
        if shiboken6.isValid(win):
            shiboken6.delete(win)
        if profile is not None and shiboken6.isValid(profile):
            shiboken6.delete(profile)
