import copy
import sys
import threading
from time import monotonic
from datetime import datetime
from pathlib import Path
from typing import NamedTuple
from PySide6.QtCore import Qt,Signal,QObject,QTimer
from PySide6.QtWidgets import (QWidget,QFrame,QVBoxLayout,QHBoxLayout,
    QMainWindow,QScrollArea,QMessageBox,QDialog,QFileDialog,QMenu,QApplication,QSystemTrayIcon)
from . import APP_NAME,desktop,engine
from .branding import tray_icon
from .shortcuts import launcher, desktop_shortcut
from .targets import TARGETS, WEB_PAIRS, WEB_BROWSERS
from . import antigravity
from .store import Store,fetch_subscription,parse_subscription_report
from .session import Session
from .panels import NetworkPanels
from .proxy_pages import ProxyPages,PendingCore
from .account_scope import AccountScope
from .login_review import LoginReview, login_source
from .inline_panel import InlinePanels
from .model import validate_owners,read_state,uid,by_id,replace_subscription,unique_nodes,node_label
from .dialogs import AccountForm,RefreshForm,SubForm
from .dashboard import Dashboard
from .desktop_option import desktop_reason
from .local_sync import LocalSync
from .verge_catalog import filter_info_nodes, ignore_verge
from .guide import GuideMixin
from .network_hub import NetworkHub
from .onboarding import SetupWizard
from .entitlements import edit_card_times
from .account_directory import AccountDirectory
from .reminders import ReminderManager, apply_subscription_expiry
from .subscription_stats import apply_subscription_stats
from .theme import FONT_OPTIONS,Choice,Toggle,icon_label,CSS,icon,brand,label,button,row,card,init_fonts


class ServiceTab(NamedTuple):
    title: str
    web: str
    app: str
    app_label: str
    icon: str
    accent: str
    tint: str


_SERVICES = {
    "Claude": ServiceTab("Claude", "browser", "desktop", "Claude Desktop", "app", "#c66442", "#fdf0e9"),
    "Google": ServiceTab("Gemini", "gemini_web", "antigravity", "反重力桌面端", "spark", "#486cce", "#edf2ff"),
    "OpenAI": ServiceTab("ChatGPT", "gpt_web", "gpt_app", "Edge 应用模式", "chat", "#26746a", "#e5f3ef"),
}


class Events(QObject):
    session=Signal(str,object)
    task=Signal(object,object)
    exit_changed=Signal()


def load_nodes(source,value,*,metadata=None,direct=False):
    if source=="url":
        headers = {}
        options={"metadata":headers} if metadata is not None else {}
        if direct is not False:options["direct"]=direct
        raw=fetch_subscription(value,**options)
        if metadata is not None:metadata.update(headers)
    else:
        with open(value,"rb") as f: raw=f.read(4*1024*1024+1)
        if len(raw)>4*1024*1024: raise ValueError("订阅文件超过 4 MiB。")
    catalog = []
    nodes,skipped=parse_subscription_report(raw, catalog=catalog)
    if metadata is not None:
        metadata["catalog"] = catalog
        filter_info_nodes(catalog, metadata)
    if not catalog or (not nodes and metadata is None):raise ValueError("没有可用节点。" + "　".join(f"{reason} × {n}" for reason,n in skipped.items()))
    return nodes,skipped


class MainWindow(Dashboard,GuideMixin,NetworkHub,LocalSync,AccountScope,LoginReview,InlinePanels,NetworkPanels,ProxyPages,QMainWindow):
    edit_card_times = edit_card_times
    services = _SERVICES
    # Keep stable page keys for queued tasks, inline guests and account scope checks.
    pages = ["概览", "线路详情", "环境检测", "网络配置", "网络配置", "网络配置",
             "网络配置", "账号管理", "第三方服务", "设置", "使用教程", "网络配置"]
    def __init__(self,store=None,*,scan_local=None):
        super().__init__()
        self.store=store if store is not None else Store()
        self.state=read_state(self.store)
        init_fonts(QApplication.instance(), self.state.get("font", "modern"))
        self.setup_scan(store is None if scan_local is None else scan_local)
        self.mask_subscription_names = self.state.get("hide_nodes", self.state.get("privacy", False))
        self.events=Events(self);self.events.session.connect(self.receive_route);self.events.task.connect(self.on_task)
        self.init_scope();self.session=Session(lambda *_:None)
        self.mode="idle";self.front="";self.last_check="";self.actual="";self.mismatch="";self.port=0;self.account_id=""
        self.logs=[];self.busy=False;self.app_open=set();self.navindex=0;self.closing=False;self.attempt=""
        self.probe_names=[];self.last_error="";self.inline_blocked=False
        self.init_review()
        self.info=None;self.core_ok=None;self.ag_info=None;self.edge_info=None;self.chrome_info=None
        self.browser_icons={}
        self.account_search=""
        self.account_route_filter=""
        self.account_service_filter=""
        self.account_tag_filter=""
        self._confirming_close=self._confirming_session_exit=False
        self._held_task=None
        self.account_products={}
        self.setWindowTitle(APP_NAME);self.setWindowIcon(brand(64))
        self.discreet = False
        self.settings_origin = 0
        self.node_view = {}
        self.environment_tab = "checks"
        screen=self.screen().availableGeometry()
        self.resize(min(1190,screen.width()-36),min(816,screen.height()-64))
        self.setMinimumSize(890,650)
        self.setup_panels()
        root=QWidget()
        root.setObjectName("window")
        self.setCentralWidget(root)
        h=QHBoxLayout(root)
        h.setContentsMargins(0,0,0,0)
        h.setSpacing(0)
        self.build_sidebar(h)
        self.tray=None;self.force_exit=False
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray=QSystemTrayIcon(tray_icon("idle"), self)
            self.tray_menu=QMenu(self)
            for name,fn in [("显示主窗口",self.restore_window),("检查出口 IP",self.check_exit),("停止线路",self.stop_line),("完全退出",self.exit_now)]:
                self.tray_menu.addAction(name).triggered.connect(fn)
            self.tray.setContextMenu(self.tray_menu)
            self.tray.activated.connect(lambda reason:self.restore_window() if reason in (QSystemTrayIcon.Trigger,QSystemTrayIcon.DoubleClick) else None)
            self.tray.show()
        self.reminders = ReminderManager(self, notify=store is None)
        if self.tray:
            exit_action = self.tray_menu.actions()[-1]
            reminder_action = self.tray_menu.addAction("到期提醒", self.reminders.open_center)
            self.tray_menu.insertAction(exit_action, reminder_action)
        self.scroll=QScrollArea();self.scroll.setWidgetResizable(True);self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff);h.addWidget(self.scroll,1)
        self.setStyleSheet(CSS);self.goto(0)
        self.scan_if_due()

    def selected(self):
        return by_id(self.state["accounts"],self.state["selected"])
    def ip_text(self,s):
        return "•••  •••  •••  •••" if s and (self.discreet or self.state.get("privacy",True)) else s
    def save(self,mutator):
        if self.closing:
            return False
        try:
            previous = self.selected()
            d=copy.deepcopy(self.state);mutator(d);validate_owners(d)
            if d["selected"]!=self.state["selected"] and not self.ensure_inline_stopped():
                return False
            self.store.save(d);self.state=d
            self.pending_exit_records.clear()
            self.unsaved_exit_records.clear()
            self.reminders.refresh()
            if (previous and previous.get("exit_check") and previous["id"] == d["selected"]
                    and "exit_check" not in self.selected() and self.mode == "failed"):
                self.clear_evidence()
            return True
        except Exception as e:
            self.warn(str(e) if isinstance(e,ValueError) else "本机资料无法安全保存。");return False
    def warn(self,msg): QMessageBox.warning(self,APP_NAME,msg)
    def ask(self,msg): return QMessageBox.question(self,APP_NAME,msg,QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes
    def stopped(self):
        if self.session.active or self.busy or self.route_token or self.pending_account or self.mode=="stop_failed":
            self.warn("请先停止当前线路并等待操作结束。");return False
        return True
    def log(self,msg):
        t=datetime.now().strftime("%H:%M:%S");self.logs=(self.logs+[(t,msg)])[-120:]
    def goto(self,ix):
        if ix == 8 and (self.pending_account or self.closing):
            ix=0
        if ix == 9 and self.navindex != 9:
            self.settings_origin = self.navindex if self.navindex != 8 else 0
        if ix != 6:
            self.node_view = {}
        if ix != 0:
            self.mask_home()
        self.inline_index=None
        self.navindex=ix
        if ix == 6 and not self.busy:
            self.scan_if_due()
        self.draw()

    def draw(self, *, exit_only=False):
        self.events.exit_changed.emit()
        self.sync_sidebar()
        if exit_only and self.navindex == 7 and self.scroll.widget():
            directory = self.scroll.widget().findChild(AccountDirectory)
            if directory:
                for tile in directory.grid.tiles:
                    tile.update_primary()
                    if tile.current:
                        tile.update_exit()
                return
        key=self.inline_key()
        if self.inline_blocked:return
        if self.navindex==8 and (self.pending_account or self.closing):
            self.goto(0)
            return
        if self.inline_host is not None and self.inline_host.key==key and not self.inline_host.closed:return
        if not self.ensure_inline_stopped():return
        previous = self.scroll.widget()
        directory = previous.findChild(AccountDirectory) if previous and self.navindex == 7 else None
        keep_grid = self.navindex == 6 and previous and previous.findChild(QWidget, "nodeGrid")
        position = self.scroll.verticalScrollBar().value() if directory or keep_grid else 0
        cursor = directory.search.cursorPosition() if directory and directory.search.hasFocus() else None
        focus = directory.focus_key() if directory else None
        old=self.scroll.takeWidget()
        if old:old.deleteLater()
        p=QWidget();p.setObjectName("page");self.layout=QVBoxLayout(p);self.layout.setContentsMargins(26,22,26,22);self.layout.setSpacing(15)
        if self.navindex == 7:
            self.layout.setContentsMargins(22, 24, 22, 18)
        if key:
            self.inline_index=key[0]
            self.render_inline(key,p)
        else:
            pages = (self.home, self.overview, self.environment_hub, self.network_hub,
                     self.network_hub, self.network_hub, self.network_hub, self.accounts,
                     None, self.settings, self.tutorial, self.network_hub)
            pages[self.navindex]()
            self.layout.addStretch()
        self.scroll.setWidget(p)
        if keep_grid and position:
            QTimer.singleShot(0, p, lambda: self.scroll.verticalScrollBar().setValue(position))
        if directory:
            updated = p.findChild(AccountDirectory)
            QTimer.singleShot(0, updated, lambda: updated.restore_view(self.scroll, position, cursor, focus))
    def ensure_inline_stopped(self):
        if self.close_inline():
            self.inline_blocked=False
            return True
        self.pending_account=None
        self.closing=self.force_exit=False
        if not self.inline_blocked:
            self.inline_blocked=True
            self.inline_index=None
            page=self.scroll.widget()
            tools=page.findChild(QFrame,"inlineTools") if page else None
            if tools:tools.hide()
            retry=button("重试关闭","primary",self.retry_inline,"refresh")
            retry.setObjectName("retryInline")
            self.textcard("内嵌网页尚未退出","已暂停打开新窗口和切换账号。请确认旧网页关闭后再继续。",retry)
            self.layout.addStretch()
            self.log("内嵌网页退出未确认，已保留原账号。")
        return False
    def retry_inline(self):
        if self.ensure_inline_stopped():
            self.goto(0 if self.navindex==8 else self.navindex)
    def heading(self,text,action=None):
        if self.navindex == 1:
            text = "线路详情"
        bar = row()
        if self.navindex in (1,9):
            back = button("", "tool", lambda: self.goto(0 if self.navindex == 1 else self.settings_origin), "back")
            back.setAccessibleName("返回")
            back.setFixedSize(34,34)
            bar.addWidget(back)
        bar.addWidget(label(text,"title"))
        bar.addStretch()
        if action is not None:
            bar.addWidget(action)
        self.append_tools(bar)
        self.layout.addLayout(bar)
    def textcard(self,title,body,act=None):
        w,v=card();v.addWidget(label(title,"section"));t=label(body,"sub");t.setWordWrap(True);v.addWidget(t)
        if act:v.addLayout(row(act,None))
        self.layout.addWidget(w)

    def restore_window(self,*_):
        self.showNormal();self.raise_();self.activateWindow()
    def exit_now(self,*_):
        self.force_exit=True;self.close()
        if not self.closing:self.force_exit=False
    def check_exit(self,*_):
        if QApplication.activeModalWidget() or self.closing:
            return
        if not self.selected():
            self.restore_window();self.goto(0);self.account_form();return
        if self.can_probe_exit(self.state["selected"]):
            self.start("check" if self.mode=="up" else "verify")
    def can_change_target(self):
        return not self.inline_blocked and not self.pending_account and not self.busy and not self.closing and self.mode in ("up","idle","failed")

    def service_target(self,group):
        target=self.preference("target","desktop")
        if TARGETS[target].service==group:return target
        saved=(self.selected() or {}).get("service_targets",{}).get(group)
        web=_SERVICES[group].web
        return saved or (WEB_PAIRS[web] if self.preferred_browser()=="Chrome" else web)

    def change_target(self,key):
        if key not in TARGETS or not self.can_change_target():
            self.draw();return False
        if self.preference("target","desktop")!=key:
            def update(state):
                owner=by_id(state["accounts"],state["selected"]) if state["selected"] else state
                previous=self.preference("target","desktop")
                owner["target"]=key
                if self.selected():
                    saved=owner.setdefault("service_targets",{})
                    saved[TARGETS[previous].service]=previous
                    saved[TARGETS[key].service]=key
                if key in WEB_BROWSERS:owner["web_browser"]=WEB_BROWSERS[key]
            if not self.save(update):
                self.draw();return False
            self.last_env=[];self.env_time=""
            self.reveal_timer.stop();self.reveal=None
        self.draw()
        return True

    def preferred_browser(self):
        return WEB_BROWSERS.get(self.preference("target","desktop"),self.preference("web_browser","Edge"))

    def launch_web(self,key,owner):
        if key in WEB_BROWSERS:
            self.launch_entry(key,owner)

    def accounts(self):
        self.layout.addWidget(AccountDirectory(self))

    def settings(self):
        self.heading("设置")
        frame=QWidget()
        frame.setStyleSheet("""
            QFrame#settingsPanel {background:#fff; border:1px solid #dce4f1; border-radius:17px;}
            QLabel#settingsHeading {font-size:17px; font-weight:700; color:#192f58;}
            QLabel#settingsName {font-size:14px; font-weight:600; color:#39445b;}
            QLabel#settingsDetail {font-size:13px; color:#65738a;}
            QFrame#settingsLine {border:0; background:#e9ecf2;}
            QPushButton#scanLocal {color:#465892; background:#eff2fb; border:1px solid #dce2f2;
                border-radius:8px; padding:1px 9px; min-height:26px; font-size:12px;}
            QPushButton#scanLocal:hover {background:#e4eaf8; border-color:#aab9e6;}
            QPushButton#scanLocal:focus {border-color:#6379d8;}
            QPushButton#scanLocal:pressed {background:#d9e3ff;}
            QComboBox#settingsInterval {font-size:13px; background:#f4f6fa; color:#374862;
                border:1px solid #dce2ed; border-radius:8px; padding:2px 3px 2px 8px;}
        """)
        def field(text,name):
            item=label(text)
            item.setObjectName(name)
            return item
        def note(text):
            item=field(text,"settingsDetail");item.setWordWrap(True)
            return item
        def panel(title,action=None):
            box=QFrame();box.setObjectName("settingsPanel")
            items=QVBoxLayout(box);items.setContentsMargins(18,17,18,17);items.setSpacing(12)
            title=field(title,"settingsHeading")
            glyph = {"本机组件":"layers", "运行偏好":"gear", "隐私":"lock"}[title.text()]
            head = row(icon_label(glyph, "#536ad4", 19), title, None)
            if action:
                head.addWidget(action)
            items.addLayout(head)
            return box,items
        def line(layout):
            hair=QFrame();hair.setObjectName("settingsLine");hair.setFixedHeight(1);layout.addWidget(hair)
        columns=QHBoxLayout(frame);columns.setContentsMargins(0,0,0,0);columns.setSpacing(14)
        scan=button("检测","quiet",self.detect,"scan");scan.setObjectName("scanLocal")
        scan.setEnabled(not self.busy and not self.pending_account and not self.closing and self.mode!="stop_failed")
        components,installed=panel("本机组件",scan)
        for index,(glyph,color,tint,title,value) in enumerate((
            ("app","#af593f","#faebe2","Claude Desktop",self.info),
            ("chat","#227563","#e5f6ee","ChatGPT Desktop",desktop_reason()),
            ("gravity","#49738e","#e7f1f5","Antigravity",self.ag_info),
            ("globe","#3b827f","#e7f4f1","Microsoft Edge",self.edge_info),
            ("globe","#5574b2","#ebeffa","Google Chrome",self.chrome_info),
            ("layers","#7868a3","#f0ecf8","Mihomo",self.core_ok))):
            if index:line(installed)
            mark=icon_label(glyph,color,18);mark.setFixedSize(32,32);mark.setAlignment(Qt.AlignCenter)
            mark.setStyleSheet(f"background:{tint};border-radius:9px;")
            entry=QHBoxLayout();entry.setSpacing(10);entry.addWidget(mark)
            detail=QVBoxLayout();detail.setSpacing(2);detail.addStretch()
            detail.addWidget(field(title,"settingsName"));detail.addWidget(note(value or "待检测"))
            detail.addStretch();entry.addLayout(detail,1);installed.addLayout(entry,1)
        columns.addWidget(components,1)
        right=QVBoxLayout();right.setSpacing(12)
        preferences,options=panel("运行偏好")
        line(options)
        tray_title = "菜单栏" if sys.platform == "darwin" else "托盘"
        tray=Toggle(f"关闭主窗口后在{tray_title}运行")
        tray.setChecked(self.state.get("background",True) and self.tray is not None);tray.setEnabled(bool(self.tray))
        tray.toggled.connect(lambda val:self.save(lambda d:d.update(background=val)))
        options.addLayout(row(field(tray_title + "运行","settingsName"),None,tray))
        options.addWidget(note(f"线路运行时，关闭窗口后驻留{tray_title}。"))
        badges = row()
        for status, title in (("idle","未连接"), ("testing","验证中"), ("up","已验证"), ("failed","异常")):
            badges.addWidget(icon_label(tray_icon(status), size=18))
            badges.addWidget(field(title,"settingsDetail"))
            badges.addStretch()
        options.addLayout(badges)
        line(options)
        shortcut = button("创建", "quiet", ic="box")
        shortcut.setObjectName("createDesktopShortcut")
        shortcut.setAccessibleName("创建桌面快捷方式")
        shortcut.setEnabled(launcher() is not None)
        shortcut.setToolTip("将当前程序添加到桌面" if shortcut.isEnabled() else "请在打包的发行版中使用")
        def create_link():
            try:
                exe = launcher()
                if not exe:
                    return
                _, created = desktop_shortcut(exe)
            except FileExistsError:
                self.warn("桌面已有同名快捷方式，指向其他位置。请先重命名旧快捷方式。")
            except OSError:
                self.warn("无法创建快捷方式，请检查桌面目录是否可写。")
            else:
                shortcut.setText("已创建" if created else "已存在")
        shortcut.clicked.connect(create_link)
        options.addLayout(row(field("桌面快捷方式","settingsName"),None,shortcut))
        line(options)
        timer=Choice();timer.setObjectName("settingsInterval");timer.setFixedWidth(95)
        for secs in (30,60,120,300):timer.addItem(f"{secs} 秒",secs)
        timer.setCurrentIndex(max(0,timer.findData(self.preference("interval",60))))
        timer.currentIndexChanged.connect(lambda i:self.set_preference("interval",timer.itemData(i)))
        timer.setAccessibleName("出口复测间隔");timer.setToolTip("下次启动线路时生效")
        options.addLayout(row(field("出口复测间隔","settingsName"),None,timer))
        line(options)
        fonts = Choice()
        fonts.setObjectName("interfaceFont")
        fonts.setAccessibleName("界面字体")
        for key, caption in FONT_OPTIONS.items():
            fonts.addItem(caption, key)
        fonts.setCurrentIndex(max(0, fonts.findData(self.state.get("font", "modern"))))
        def apply_font(index):
            key = fonts.itemData(index)
            if key in FONT_OPTIONS and self.save(lambda d: d.update(font=key)):
                init_fonts(QApplication.instance(), key)
                self.setStyleSheet(CSS)
            self.draw()
        fonts.activated.connect(apply_font)
        options.addLayout(row(field("界面字体", "settingsName"), None, fonts))
        right.addWidget(preferences, 5)
        privacy,items=panel("隐私")
        line(items);masked=self.state.get("privacy",True)
        hide=Toggle("隐藏出口 IP");hide.setChecked(masked)
        hide.toggled.connect(lambda val:self.save(lambda d:d.update(privacy=val,hide_nodes=d.get("hide_nodes",d.get("privacy",False)))) and self.reset_visibility())
        items.addLayout(row(field("隐藏出口 IP","settingsName"),None,hide))
        line(items)
        hide_nodes=Toggle("默认隐藏节点名称")
        hide_nodes.setChecked(self.state.get("hide_nodes",self.state.get("privacy",False)))
        hide_nodes.toggled.connect(lambda val:self.save(lambda d:d.update(hide_nodes=val)) and self.reset_visibility())
        items.addLayout(row(field("默认隐藏节点名称","settingsName"),None,hide_nodes))
        line(items)
        storage = "资料密钥保存在 macOS 钥匙串。" if sys.platform == "darwin" else "代理凭证由 Windows 加密。"
        items.addWidget(note(storage + "移除账号配置后，本机登录目录仍会保留。"))
        right.addWidget(privacy, 3)
        columns.addLayout(right,1);frame.setMaximumHeight(830);self.layout.addWidget(frame,1)
    def reset_visibility(self):
        self.mask_subscription_names = self.discreet or self.state.get("hide_nodes", self.state.get("privacy", False))
        self.node_view.pop("private", None)
        self.reveal_timer.stop();self.reveal=None;self.draw()
    def detect(self):
        if self.busy:return
        def job():
            d=desktop.identify()
            try:c=engine.core_label()
            except engine.EngineError:c="未找到兼容内核"
            ag=antigravity.identify()
            try:desktop.edge_executable();edge="已安装"
            except desktop.DesktopError:edge="未找到"
            try:desktop.chrome_executable();chrome="已安装"
            except desktop.DesktopError:chrome="未找到"
            return (d.version if d.available else d.reason,c,ag.version if ag.available else ag.reason,edge,chrome)
        self.task(job,lambda data:self.detected(data))
    def detected(self,data):
        self.info,self.core_ok,self.ag_info,self.edge_info,self.chrome_info=data;self.browser_icons.clear();self.draw()
    def export(self):
        p,_=QFileDialog.getSaveFileName(self,"导出诊断记录","AI网络诊断.txt","文本 (*.txt)")
        if not p:return
        try:Path(p).write_text("\n".join(t+"  "+s for t,s in self.logs)+"\nDNS、IPv6、WebRTC 未独立验证；未启用系统级拦截。\n",encoding="utf-8-sig")
        except OSError:self.warn("记录未能写入。")
    def task(self,fn,done):
        if self.busy or self.pending_account or self.closing or self.mode=="stop_failed":return
        token=self.task_token=object()
        owner=self.state["selected"]
        self.busy=True;self.draw()
        def work():
            try:result=(True,fn())
            except PendingCore as e:result=(False,e)
            except Exception as e:
                msg=str(e) if isinstance(e,ValueError) else "无法读取所选来源。请检查文件、代理或组件。"
                result=(False,msg)
            self.events.task.emit((token,owner,done),result)
        threading.Thread(target=work,daemon=True).start()
    def on_task(self,context,result):
        token,owner,done=context
        if token is not self.task_token:return
        if self._confirming_close:
            # A modal question runs its own event loop. Commit a completed import
            # only if the user decides to keep this window open.
            self._held_task=(context,result)
            return
        self.task_token=None
        self.scanning=False
        self.busy=False;self.testing_env=False;self.speed_busy=False
        self._proxy_job=None
        if not result[0] and isinstance(result[1],PendingCore):
            self.unclosed_test=result[1].core
            self.stop_failure("前置测试内核尚未确认退出，请重试停止。")
            return
        if self.pending_account:
            self.finish_switch();return
        if self.closing or owner!=self.state["selected"]:return
        if result[0]:done(result[1])
        else:self.warn(result[1])
        self.draw()
    def sub_form(self,*_):
        if not self.stopped():return
        d=SubForm(self)
        try:
            if d.exec()==QDialog.Accepted:self.import_task(*d.result_data,direct=d.direct.isChecked())
        finally:d.deleteLater()
    def refresh_subscription(self,sub):
        if not self.stopped():return
        if sub.get("verge_uid"):
            self.scan_subscriptions(sid=sub["id"])
            return
        direct=False
        if sub["source"]=="url":
            d=RefreshForm(self,self.display_owner(sub["id"],sub["name"],subscription=True))
            try:
                if d.exec()!=QDialog.Accepted:return
                direct=d.direct.isChecked()
            finally:d.deleteLater()
        self.import_task(sub["name"],sub["source"],sub["value"],sub["id"],direct=direct)
    def import_task(self,name,source,value,sid=None,*,direct=False):
        if not self.stopped():return
        self.last_scan_at = monotonic()
        self.goto(6)
        self.scan_message = ""
        if not sid and source == "file":
            prior = next((s for s in self.state["subscriptions"] if s.get("source") == "file"
                          and Path(s["value"]) == Path(value)), None)
            if prior:
                self.node_view = {"sid": prior["id"]}
                self.refresh_subscription(prior)
                return
        metadata={}
        saved_id = sid or uid()
        def done(report):
            nodes,skipped=report
            def apply(d):
                if sid:
                    replace_subscription(d,sid,nodes)
                    sub=by_id(d["subscriptions"],sid)
                    sub["skipped"]=skipped
                else:
                    sub=dict(id=saved_id,name=name,source=source,value=value,nodes=nodes,skipped=skipped)
                    d["subscriptions"].append(sub)
                if "catalog" in metadata:sub["catalog"] = metadata["catalog"]
                apply_subscription_expiry(sub, metadata)
                apply_subscription_stats(sub, metadata)
            if self.save(apply):
                self.log(f"订阅已载入，{len(nodes)} 个节点，{len(unique_nodes(nodes))} 条独立线路。")
                self.node_view = {"sid": saved_id}
        self.task(lambda:load_nodes(source,value,metadata=metadata,direct=direct),done)
    def account_form(self,*_,existing=None,preset_route=None):
        # A card may predate a save from a different dialog. Edit current data only.
        if existing is not None:
            existing = by_id(self.state["accounts"], existing["id"])
            if not existing:
                self.warn("账号已移除，请返回账号管理。")
                return
        other=existing is not None and existing["id"]!=self.state["selected"]
        if other:
            if self.pending_account or self.closing or self.busy or self.mode in ("stopping","stop_failed"):
                self.warn("请等待当前操作结束后再配置。");return
        elif not self.stopped():return
        state = dict(self.state, mask_nodes=self.discreet or self.node_view.get("private", self.mask_subscription_names))
        d = AccountForm(self,state,existing) if existing else SetupWizard(self,state)
        if not existing and preset_route and preset_route in d.route_cards:
            d.route.setCurrentIndex(d.route.findData(preset_route))
        accepted = d.exec() == QDialog.Accepted
        launch = not existing and accepted and d.launch_after
        additions = d.imported_subscriptions if accepted and not existing else []
        d.deleteLater()
        if not accepted or self.closing or self.pending_account:return
        if not other and not self.stopped():return
        a=d.result_data
        def apply(state):
            if any(x["name"]==a["name"] and x["id"]!=a["id"] for x in state["accounts"]):raise ValueError("该账号名称已使用。")
            state["accounts"]=[a if x["id"]==a["id"] else x for x in state["accounts"]]
            if not existing:
                state["subscriptions"].extend(additions)
                state.pop("pending_front", None)
                state["accounts"].append(a)
            if not existing:state["selected"]=a["id"]
        if not existing and not self.usable_profile(a):return
        if self.save(apply):
            if not other:
                self.reset_account_scope()
            if not existing:
                self.account_search=""
                self.account_route_filter=""
                self.account_service_filter=""
                self.account_tag_filter=""
            self.goto(self.navindex if existing and self.navindex in (5,6,7,11) else 0)
            if launch:
                self.launch_entry(a["target"], a["id"])

    def copy_route(self, account):
        if not self.stopped():return
        saved=by_id(self.state["accounts"],account["id"])
        if not saved:return
        # Copy routing inputs only. A new identity must never inherit proof or profile bindings.
        fields=("route","sub","front","front_alias","residential","expected","blocked","interval")
        draft={k:copy.deepcopy(saved[k]) for k in fields if k in saved}
        draft.update(id=uid(),name="",last="")
        form=AccountForm(self,dict(self.state, mask_nodes=self.mask_subscription_names),draft,title="复制线路到新账号")
        try:
            form.name.setFocus()
            if form.exec()!=QDialog.Accepted or self.closing or not self.stopped():return
            created=form.result_data
            if created["id"] != draft["id"] or not self.usable_profile(created):return
            def append(state):
                if any(a["name"]==created["name"] for a in state["accounts"]):
                    raise ValueError("该账号名称已使用。")
                if not by_id(state["accounts"], saved["id"]):
                    raise ValueError("原账号已移除。")
                state["accounts"].append(created)
            if self.save(append):
                self.account_search=self.account_route_filter=self.account_service_filter=self.account_tag_filter=""
                self.goto(7)
        finally:
            form.deleteLater()

    def remove_account(self,a):
        if not self.stopped() or not self.ask("移除该账号的线路配置？已有应用登录目录会保留。"):return
        def apply(d):
            d["accounts"]=[x for x in d["accounts"] if x["id"]!=a["id"]]
            if d["selected"]==a["id"]:d["selected"]=d["accounts"][0]["id"] if d["accounts"] else ""
        if self.save(apply):
            self.account_products.pop(a["id"],None)
            self.reset_account_scope();self.draw()
    def remove_sub(self,s):
        if not self.stopped():return
        if any(a["sub"]==s["id"] for a in self.state["accounts"]):self.warn("仍有账号使用这个订阅。");return
        def remove(d):
            ignore_verge(d,s)
            if d.get("pending_front", {}).get("sub")==s["id"]:
                d.pop("pending_front", None)
            d["subscriptions"]=[v for v in d["subscriptions"] if v["id"]!=s["id"]]
        if self.ask("从管理器移除此订阅？原订阅文件会保留。") and self.save(remove):self.draw()
    def clear_evidence(self):
        self.rechecking=False
        self.exit_generation=None
        self.clear_review()
        self.reset_metrics()
        self.reveal_timer.stop();self.reveal=None;self.mismatch=""
        self.mode="idle";self.last_error="";self.actual="";self.front="";self.probe_names=[];self.port=0;self.sockets="未采样";self.app_open.clear();self.last_check=""
    def start(self,what):
        if sys.platform == "darwin" and what in ("desktop","antigravity"):
            self.warn("Mac 版暂不支持此桌面客户端，请选择 Chrome 或 Edge 网页入口。")
            return
        a=self.selected()
        if not a or self.inline_blocked or self.busy or self.closing or self.pending_account or self.mode in ("stopping","stop_failed"):return
        def context():
            return (self.state["selected"],self.route_token,self.exit_generation,self.session,
                    self.session.active,self.mode,self.port,self.preference("target","desktop"))
        decision=context()
        if not self.session.active and not self.usable_profile(a):return
        if what=="webrtc":
            name=self.preferred_browser()
            if not self.ask(f"将在此账号的 Claude 专用 {name} 中打开 BrowserLeaks，检测网站会看到本次连接的出口。若该窗口正在使用，请先关闭。"):return
            if name=="Chrome":what="webrtc_chrome"
        native=what in ("desktop","antigravity")
        if native and what not in self.confirmed:
            if not self.ask(login_source(what)[1]+"\n\n日常浏览器、外部回调和 MCP 可能使用其他网络。未启用系统级防直连，线路失效时会关闭受管窗口。继续打开 "+TARGETS[what].title+"？"):return
        if (context()!=decision or self.closing or self.pending_account or self.inline_blocked or self.busy):
            return
        if native:self.confirmed.add(what)
        if self.session.active:
            if self.mode=="up":
                if (what == "check" and self.rechecking) or self.route_scope() is None:
                    return
                try:
                    self.session.request(what, generation=self.exit_generation)
                except ValueError:
                    self.log("当前线路正在切换，请稍后再试。")
                    return
                if what == "check":
                    self.rechecking = True
                    self.draw(exit_only=True)
                self.log("已请求重新核验出口。" if what=="check" else "已请求打开受管窗口。")
            return
        if self.route_token is not None:return
        self.clear_evidence();self.mode="testing";self.account_id=a["id"];self.log("开始验证线路。")
        self.draw(exit_only=True)
        token=self.route_token=object()
        owner=a["id"]
        self.session=Session(lambda event,data:self.events.session.emit(event,(token,owner,data)))
        self.session.interval=self.preference("interval",60)
        try:self.session.start(copy.deepcopy(a),copy.deepcopy(by_id(self.state["subscriptions"],a.get("sub",""))),what)
        except (RuntimeError,ValueError,OSError):
            self.route_token=None;self.clear_evidence();self.draw()
            self.warn("启动失败，未切换账号或使用默认网络。")
    def retry_test_shutdown(self):
        if not self.unclosed_test:return
        try:self.unclosed_test.stop()
        except Exception:
            self.stop_failure("测试内核退出尚未确认，请稍后重试。");return
        self.unclosed_test=None
        self.clear_evidence();self.draw()
    def stop_line(self,*_):
        if self.unclosed_test:self.retry_test_shutdown();return
        if self.mode=="stop_failed":
            self.mode="stopping";self.session.stop();self.draw();return
        if not self.session.active or self.mode=="stopping":return
        guard=(self.session,self.route_token,self.exit_generation)
        if self.app_open and not self.ask("停止会关闭本次启动的窗口，请先保存工作。"):return
        if (guard!=(self.session,self.route_token,self.exit_generation) or not self.session.active
                or self.mode in ("stopping","stop_failed") or self.closing):return
        self.mode="stopping";self.session.stop();self.draw()
    def on_event(self,event,d):
        if (event in ("recheck","app","app_closed","sockets","socket_tick","snapshot","snapshot_unavailable")
                and "generation" in d and (type(d["generation"]) is not int or d["generation"]!=self.exit_generation)):
            return
        if event=="stop_failed":
            self.stop_failure(d["message"]);return
        if event in ("snapshot","snapshot_unavailable"):
            self.metrics_event(event,d);return
        if event in ("lost","ended","failed","verified"):
            self.reset_metrics()
            self.clear_review()
        if event in ("lost","failed","ended"):
            self.exit_generation=None
            self.rechecking=False
            self.reveal_timer.stop();self.reveal=None
            self.actual="";self.last_check="";self.probe_names=[]
        if event=="try":
            if self.mode!="stopping":self.mode="testing"
            self.attempt=f'{d["i"]} / {d["total"]}'
            self.log(f'尝试线路 {d["i"]}/{d["total"]}。')
        elif event=="attempt_failed":self.log(d["message"])
        elif event=="probe_complete":
            self.record_exit("passed", latency_ms=d.get("latency_ms"))
            self.log("双点核验通过，正在关闭临时线路。")
        elif event=="verified":
            if self.mode=="stopping":return
            self.exit_generation = d.get("generation")
            self.mode="up";self.front=node_label(d["front"],"");self.actual=d["ip"];self.port=d["port"];self.probe_names=d["probes"];self.last_check=datetime.now().strftime("%H:%M:%S");self.log("两个独立探测点的出口 IPv4 一致。")
            self.record_exit("passed", node=d["fp"], latency_ms=d.get("latency_ms"))
        elif event=="recheck":
            manual = d.get("manual", False)
            if manual:
                self.rechecking = False
            self.actual=d["ip"];self.probe_names=d["probes"]
            self.last_check=datetime.now().strftime("%H:%M:%S");self.log("启动前出口复测通过。" if d.get("launch") else "出口复测通过。")
            # Automatic checks update the UI immediately and share the next save or session close.
            self.record_exit("passed", defer=not manual, latency_ms=d.get("latency_ms"))
        elif event=="app":
            self.window_changed(d["which"],opened=True,instance=d.get("instance"))
            self.app_open.add(d["which"]);self.log("受管窗口已启动。")
        elif event=="app_closed":
            self.window_changed(d["which"],opened=False)
            self.app_open.discard(d["which"]);self.log("受管窗口已退出。")
        elif event in ("sockets","socket_tick"):
            if event=="sockets":self.sockets=d["summary"]
            self.socket_stamp=d.get("stamp") if self.sockets!="未采样" else None
            self.refresh_observation()
            return
        elif event=="app_error":
            self.log(d["message"]);self.warn(d["message"])
        elif event=="lost":
            self.record_loss()
            self.mode="lost";self.port=0;self.sockets="未采样";self.app_open.clear();self.log(d["message"]);self.log("正在关闭受管窗口并重试当前线路。")
        elif event=="failed":
            self.mismatch=d.get("observed","")
            if d.get("check_result"):
                self.record_exit(d["check_result"], latency_ms=d.get("latency_ms"))
            self.mode="failed";self.last_error=d["message"];self.log(d["message"])
        elif event=="log":self.log(d["message"])
        elif event=="ended":
            self.flush_exit_records()
            self.app_open.clear();self.port=0;self.sockets="未采样"
            if self.mode!="failed":self.clear_evidence()
            else:self.actual="";self.probe_names=[]
            self.log("本次线路已停止。")
            new=self.pending_account
            if new:
                self.finish_switch();return
            if self.closing:QTimer.singleShot(40,self.close)
        if self.closing:
            return
        if event in ("log","app") and self.navindex not in (0,2):
            return
        if event == "recheck" and self.navindex == 1:
            self.events.exit_changed.emit()
            self.update_overview()
            return
        if event == "recheck" and self.navindex not in (0,2,7) and not d.get("manual"):
            return
        self.draw(exit_only=True)
    def discovery_status(self, *, cancel=False):
        """Wait for a GUI-thread acknowledgement, including a failed core shutdown."""
        status = "idle"
        for form in self.findChildren(AccountForm):
            if not form.discovery_pending():
                continue
            dialog = form._discovery
            if cancel:
                dialog.reject()
            if dialog.running:
                if status != "stop_failed":
                    status = "running"
            elif dialog.worker.core is not None:
                status = "stop_failed"
            elif form.discovery_pending() and status == "idle":
                status = "review"
        return status

    def closeEvent(self,e):
        if self.discovery_status() != "idle":
            e.ignore()
            return
        if self._confirming_close or self._confirming_session_exit:
            e.ignore()
            return
        if self.mode=="stop_failed" or self.unclosed_test:
            self.restore_window();e.ignore();return
        if self.session.active and self.tray and self.state.get("background",True) and not self.force_exit and not self.closing:
            self.hide();e.ignore();return
        # The worker may be finished but its queued result can still own a core.
        # Wait for the GUI acknowledgement before offering to discard other tasks.
        if self.cancel_proxy_test() or (self.busy and getattr(self,"_proxy_job",None) is not None):
            self.closing=True;e.ignore();QTimer.singleShot(300,self.close);return
        if self.busy and not (self.testing_env or self.speed_busy or self.closing or self.force_exit):
            self._confirming_close=True
            try:
                discard=self.ask("后台操作尚未完成。放弃本次结果并退出？")
            finally:
                self._confirming_close=False
            held,self._held_task=self._held_task,None
            if not discard:
                e.ignore()
                if held:
                    self.on_task(*held)
                return
            self.task_token=None
            self.busy=False
        self.speed_cancel.set()
        if self.session.active:
            if not self.closing:
                guard=(self.session,self.route_token,self.exit_generation)
                self._confirming_session_exit=True
                try:
                    accepted=self.ask("退出会停止专用线路，并关闭本次打开的受管窗口。继续？")
                finally:
                    self._confirming_session_exit=False
                if (not accepted or guard!=(self.session,self.route_token,self.exit_generation)
                        or not self.session.active or self.mode=="stop_failed"):
                    e.ignore();return
            self.pending_account=None
            if not self.closing or self.mode!="stopping":
                self.mode="stopping";self.session.stop()
            self.closing=True;e.ignore();QTimer.singleShot(400,self.close);return
        if self.route_token is not None:
            self.closing=True;self.pending_account=None;e.ignore();QTimer.singleShot(150,self.close);return
        if not self.ensure_inline_stopped():
            e.ignore();self.restore_window();return
        self.closing=True
        self.flush_exit_records()
        if self.tray:self.tray.hide()
        e.accept()
