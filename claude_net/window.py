import copy
import os
import re
import threading
from datetime import datetime
from html import escape
from pathlib import Path
from typing import NamedTuple
from PySide6.QtCore import Qt,Signal,QObject,QTimer,QSize
from PySide6.QtWidgets import (QWidget,QFrame,QVBoxLayout,QHBoxLayout,QGridLayout,QStackedWidget,
    QMainWindow,QScrollArea,QMessageBox,QDialog,QSizePolicy,QPlainTextEdit,QFileDialog,QMenu,QApplication,QSystemTrayIcon,QInputDialog,QCheckBox)
from . import APP_NAME,desktop,engine
from .targets import TARGETS, WEB_PAIRS, WEB_TABS, WEB_BROWSERS
from . import antigravity
from .store import Store,fetch_subscription,parse_subscription_report
from .session import Session
from .panels import NetworkPanels
from .proxy_pages import ProxyPages,protocol,PendingCore
from .account_scope import AccountScope
from .login_review import LoginReview, login_source
from .inline_panel import InlinePanels
from .model import validate_owners,read_state,uid,by_id,replace_subscription,unique_nodes,node_label
from .dialogs import AccountForm,RefreshForm,SubForm
from .status_panel import StatusPanel
from .entitlements import time_card, edit_card_times
from .account_directory import AccountDirectory
from .reminders import ReminderManager, apply_subscription_expiry
from .subscription_stats import apply_subscription_stats
from .subscription_view import subscription_board
from .theme import Choice,DisclosureButton,Toggle,icon_label,divider,CSS,icon,brand,label,button,row,card,init_fonts,browser_icon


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
    "OpenAI": ServiceTab("ChatGPT", "gpt_web", "gpt_app", "桌面网页窗口", "chat", "#26746a", "#e5f3ef"),
}


class Events(QObject):
    session=Signal(str,object)
    task=Signal(object,object)
    exit_changed=Signal()


def load_nodes(source,value,*,metadata=None,direct=False):
    if source=="url":
        options={"metadata":metadata} if metadata is not None else {}
        if direct is not False:options["direct"]=direct
        raw=fetch_subscription(value,**options)
    else:
        with open(value,"rb") as f: raw=f.read(4*1024*1024+1)
        if len(raw)>4*1024*1024: raise ValueError("订阅文件超过 4 MiB。")
    nodes,skipped=parse_subscription_report(raw)
    if not nodes:raise ValueError("没有可用节点。" + "　".join(f"{reason} × {n}" for reason,n in skipped.items()))
    return nodes,skipped


class MainWindow(AccountScope,LoginReview,InlinePanels,NetworkPanels,ProxyPages,QMainWindow):
    edit_card_times = edit_card_times
    pages=["保护","概览","环境检测","连接","规则","代理","Clash 配置","账号总览","AI充值与中转站","设置"]
    def __init__(self,store=None):
        super().__init__()
        init_fonts(QApplication.instance())
        self.store=store if store is not None else Store()
        self.state=read_state(self.store)
        self.mask_subscription_names = self.state.get("privacy", False)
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
        self.resize(1080,790);self.setMinimumSize(890,650);self.setup_panels()
        root=QWidget();root.setObjectName("window");self.setCentralWidget(root);h=QHBoxLayout(root);h.setContentsMargins(0,0,0,0);h.setSpacing(0)
        side=QFrame();side.setObjectName("side");side.setFixedWidth(192);h.addWidget(side);v=QVBoxLayout(side);v.setContentsMargins(12,24,12,16);v.setSpacing(5)
        logo=icon_label(brand(39),size=39);logo.setObjectName("sidebarBrandIcon");words=QVBoxLayout();words.addWidget(label(APP_NAME,"brand"))
        rh=QHBoxLayout();rh.setSpacing(10);rh.addSpacing(6);rh.addWidget(logo);rh.addLayout(words);rh.addStretch();v.addLayout(rh);v.addSpacing(17)
        self.nav=[]
        for i,(name,ic) in enumerate(zip(self.pages,["shield","chart","pulse","swap","list","globe","bolt","home","wallet","gear"])):
            b=button("   "+name,"nav",lambda _,ix=i:self.goto(ix),ic);b.setCheckable(True);b.setIconSize(QSize(18,18));self.nav.append(b)
        self.sidebar_scroll=QScrollArea();self.sidebar_scroll.setObjectName("sidebarScroll")
        self.sidebar_scroll.setWidgetResizable(True)
        self.sidebar_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content=QWidget();content.setObjectName("sidebarEntries")
        items=QVBoxLayout(content);items.setContentsMargins(0,0,0,0);items.setSpacing(4)
        for i in (7,0):items.addWidget(self.nav[i])
        self.service_nav={};self.service_shortcut=False
        for group in ("OpenAI","Claude","Google"):
            tab=_SERVICES[group]
            b=button("   "+tab.title,"nav",lambda _,g=group:self.open_sidebar_service(g))
            b.setProperty("serviceShortcut",True);b.setObjectName("sideService_"+group)
            b.setAccessibleName(tab.title);b.setCheckable(True)
            b.setIconSize(QSize(18,18));b.setIcon(icon(tab.icon,tab.accent,18))
            self.service_nav[group]=b;items.addWidget(b)
        items.addSpacing(6);items.addWidget(divider());items.addSpacing(6)
        items.addWidget(self.nav[2])
        self.tools_group=DisclosureButton("   网络工具")
        self.tools_group.toggled.connect(self.toggle_tools)
        items.addWidget(self.tools_group)
        for i in (6,5,4,3,1):
            self.nav[i].setProperty("networkChild",True)
            items.addWidget(self.nav[i])
        self.toggle_tools(True)
        items.addSpacing(4);items.addWidget(divider());items.addSpacing(4)
        self.nav[8].setObjectName("sidebarRecharge")
        items.addWidget(self.nav[8]);items.addStretch()
        self.sidebar_scroll.setWidget(content)
        content.setAutoFillBackground(False);self.sidebar_scroll.viewport().setAutoFillBackground(False)
        v.addWidget(self.sidebar_scroll,1);v.addWidget(self.nav[9])
        v.addWidget(divider());v.addSpacing(8)
        self.side_status=label("未连接","sub")
        self.indicator=label();self.indicator.setFixedSize(8,8)
        v.addLayout(row(13,self.indicator,self.side_status,None))
        self.tray=None;self.force_exit=False
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray=QSystemTrayIcon(brand(32),self)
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
        self.setStyleSheet(CSS);self.goto(7 if self.state["accounts"] else 0)

    def selected(self):
        return by_id(self.state["accounts"],self.state["selected"])
    def ip_text(self,s):
        return "•••  •••  •••  •••" if s and self.state.get("privacy",True) else s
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
    def toggle_tools(self,show):
        if self.tools_group.isChecked() != show:
            self.tools_group.setChecked(show)
            return
        self.tools_group.setToolTip("收起网络工具" if show else "展开网络工具")
        self.tools_group.setAccessibleName(self.tools_group.toolTip())
        for ix in (1,3,4,5,6):self.nav[ix].setVisible(show)
    def goto(self,ix,*,service_shortcut=False):
        if ix==8 and (self.pending_account or self.closing):
            ix=0
        if ix != 6:
            self.node_view = {}
        self.service_shortcut=service_shortcut and ix==0
        if ix in (1,3,4,5,6):self.toggle_tools(True)
        if ix!=0:self.mask_home()
        self.inline_index=None
        self.navindex=ix
        for i,b in enumerate(self.nav):
            active=i==ix and not self.service_shortcut
            b.setChecked(active)
            b.setIcon(icon(b.property("glyph"),"#4658b8" if active else "#65728d",18))
        self.draw()
    def draw(self, *, exit_only=False):
        self.events.exit_changed.emit()
        active_group=TARGETS[self.preference("target","desktop")].service if self.service_shortcut else None
        for group,shortcut in self.service_nav.items():
            shortcut.setChecked(group==active_group)
            shortcut.setEnabled(self.can_change_target())
        state={"up":"出口已验证","testing":"正在验证","failed":"验证失败","lost":"线路中断","idle":"未连接","stopping":"正在停止","stop_failed":"停止未确认"}[self.mode]
        self.side_status.setText(state)
        color={"stop_failed":"#d25442","up":"#26a479","failed":"#d25442","testing":"#dc9956","lost":"#dc9956"}.get(self.mode,"#a7aaa5")
        self.indicator.setStyleSheet("background:"+color+";border-radius:4px;")
        if self.tray:self.tray.setToolTip(APP_NAME+" · "+state)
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
        p=QWidget();p.setObjectName("page");self.layout=QVBoxLayout(p);self.layout.setContentsMargins(30,25,30,25);self.layout.setSpacing(16)
        if self.navindex == 7:
            self.layout.setContentsMargins(22, 24, 22, 18)
        if key:
            self.inline_index=key[0]
            self.render_inline(key,p)
        else:
            [self.home,self.overview,self.environment,self.connections,self.rules,self.proxies,self.clash_config,self.accounts,None,self.settings][self.navindex]()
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
        self.layout.addLayout(row(label(text,"title"),None,action) if action else row(label(text,"title"),None))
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
            self.restore_window();self.goto(7 if self.state["subscriptions"] else 6);return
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

    def open_sidebar_service(self,group):
        self.change_target(self.service_target(group),from_sidebar=True)

    def change_target(self,key,*,from_sidebar=False):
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
        if from_sidebar:self.goto(0,service_shortcut=True)
        else:self.draw()
        return True

    def preferred_browser(self):
        return WEB_BROWSERS.get(self.preference("target","desktop"),self.preference("web_browser","Edge"))

    def launch_web(self,key,owner):
        if not self.selected() or self.state["selected"]!=owner or key in self.app_open:return
        if self.change_target(key):self.start(key)

    def web_actions(self,target,owner):
        tab=WEB_TABS[target]
        actions=QHBoxLayout();actions.setSpacing(10)
        for key in (WEB_PAIRS[tab],tab):
            name=WEB_BROWSERS[key]
            running=key in self.app_open
            try:
                exe=desktop.chrome_executable() if name=="Chrome" else desktop.edge_executable()
            except desktop.DesktopError:
                exe=None
            title=name+" 已启动" if running else "用 "+name+" 打开" if exe else name+" 未找到"
            item=button(title,"launch" if key==target else "webAlt",lambda _,k=key:self.launch_web(k,owner))
            item.setObjectName("launch_"+key)
            item.setEnabled(bool(exe) and not running and not self.busy and not self.pending_account and not self.closing)
            item.setToolTip("仅启动当前账号的独立窗口，断线时关闭。" if exe else "未找到系统安装的 "+name+"，请安装正式版后再试。")
            if exe and exe not in self.browser_icons:
                self.browser_icons[exe]=browser_icon(exe)
            item.setIcon(self.browser_icons.get(exe) or icon("globe"))
            item.setIconSize(QSize(19,19))
            actions.addWidget(item)
        actions.addStretch()
        return actions

    def target_picker(self,target):
        service=TARGETS[target].service
        panel=QFrame();panel.setObjectName("targets")
        layout=QHBoxLayout(panel);layout.setContentsMargins(4,4,4,4);layout.setSpacing(4)
        enabled=self.can_change_target()
        def add(box,title,key,name,checked,glyph,color):
            b=button(title,"target",lambda _,k=key:self.change_target(k))
            b.setIcon(icon(glyph,color,17));b.setObjectName(name)
            b.setCheckable(True);b.setChecked(checked);b.setEnabled(enabled);box.addWidget(b)
        for group,tab in _SERVICES.items():
            add(layout,tab.title,self.service_target(group),"group_"+group,service==group,tab.icon,tab.accent)
        tab = _SERVICES[service]
        app_icon = {"desktop":"app", "antigravity":"gravity", "gpt_app":"box"}[tab.app]
        modes=((tab.web,"网页版","globe"),(tab.app,tab.app_label,app_icon))
        modes_row=row(label("打开方式","sub"))
        for key,title,glyph in modes:
            choice=WEB_PAIRS[key] if key in WEB_PAIRS and self.preferred_browser()=="Chrome" else key
            add(modes_row,title,choice,"choose_"+key,WEB_TABS.get(target,target)==key,glyph,"#62718e")
        modes_row.insertStretch(0,1)
        service_bar=QHBoxLayout();service_bar.setSpacing(8)
        service_bar.addWidget(panel);service_bar.addLayout(modes_row,1)
        self.layout.addLayout(service_bar)

    def home(self):
        a=self.selected();has_sub=bool(self.state["subscriptions"])
        top=row(label("保护","title"),None)
        if a:
            select=Choice()
            for ac in self.state["accounts"]:select.addItem(ac["name"],ac["id"])
            select.setCurrentIndex(select.findData(a["id"]));select.setMinimumWidth(172);select.setMaximumWidth(220)
            select.setObjectName("accountPicker")
            select.setAccessibleName("当前账号")
            select.setToolTip("<qt>" + escape(a["name"]) + "</qt>")
            select.setEnabled(not self.pending_account and self.mode not in ("stopping","stop_failed"))
            select.activated.connect(lambda i:self.switch(select.itemData(i)))
            top.addWidget(select)
            verify=button("复测中…" if self.rechecking else "检查出口 IP",fn=self.check_exit,ic="refresh")
            verify.setEnabled(self.can_probe_exit(a["id"]))
            top.addWidget(verify)
            if self.mode in ("testing","up","lost","stopping","stop_failed"):
                stop=button("重试停止" if self.mode=="stop_failed" else "停止线路",fn=self.stop_line,ic="power");stop.setEnabled(self.mode!="stopping");top.addWidget(stop)
        self.layout.addLayout(top)
        target=self.preference("target","desktop")
        self.target_picker(target)
        spec=TARGETS[target]
        program=spec.launch if target in WEB_TABS else spec.title
        tab = _SERVICES[spec.service]
        glyph,color,tint = tab.icon,tab.accent,tab.tint
        if target == "antigravity":glyph="gravity"
        elif WEB_TABS.get(target) == "browser":glyph="globe"
        hero=StatusPanel(self.mode,spec.service);hero.setMinimumHeight(143)
        v=QVBoxLayout(hero);v.setContentsMargins(24,15,22,15);v.setSpacing(6)
        status={"idle":"线路待验证","testing":"正在验证线路  "+self.attempt,"up":"出口已验证","stopping":"正在停止","failed":"验证未通过","stop_failed":"上一条线路尚未关闭","lost":"线路中断，正在重试"}[self.mode]
        primary=web_actions=None
        if not a:
            status="为账号选择线路" if has_sub else "配置你的第一条线路"
            primary=button("添加账号" if has_sub else "导入订阅","launch",self.account_form if has_sub else self.sub_form,"add")
            detail="导入订阅，或直接配置无需前置的家宽代理。" if not has_sub else "可以只用订阅，也可以用它连接家宽代理。"
        else:
            name=spec.launch
            detail=("两个探测点的出口一致    ·    "+self.last_check) if self.mode=="up" else ("请先验证当前账号的出口。" if self.mode=="idle" else "正在核对当前账号的线路。")
            if self.mode=="stopping":detail="正在等待受管窗口和线路退出。"
            if self.mode in ("failed","stop_failed"):detail=self.last_error or "查看运行记录了解原因。"
            if target in WEB_TABS and self.mode in ("up","idle","failed"):
                if self.mode=="idle":detail="验证出口后打开独立窗口，断线时自动关闭。"
                web_actions=self.web_actions(target,a["id"])
            elif self.mode in ("up","idle","failed"):
                running=target in self.app_open
                primary=button(name+" 已启动" if running else ("打开 " if self.mode=="up" else "验证并打开 ")+name,
                               "launch",lambda:self.start(target),"arrow")
                primary.setEnabled(not running and not self.busy)
                if target == "gpt_app":
                    primary.setObjectName("launch_gpt_app")
                    primary.setToolTip("使用此账号的 Edge 独立资料目录打开 ChatGPT。")
                    if self.mode == "idle":
                        detail="验证出口后，使用 Edge 打开此账号的桌面网页窗口。"
                    try:
                        desktop.edge_executable()
                    except desktop.DesktopError:
                        primary.setText("Edge 未找到")
                        primary.setEnabled(False)
                        detail="桌面网页窗口需要 Edge。也可切换到网页版，使用 Chrome。"
        v.addStretch();v.addWidget(label(status,"hero"))
        detail_label=label(detail,"sub");detail_label.setStyleSheet("color:#dce3f5;")
        detail_label.setWordWrap(True);detail_label.setMaximumWidth(390)
        v.addWidget(detail_label)
        if primary:
            v.addSpacing(9)
            actions=row(primary)
            if not a and not has_sub:actions.addWidget(button("家宽免前置","webAlt",self.account_form))
            actions.addStretch();v.addLayout(actions)
        if web_actions is not None:v.addSpacing(9);v.addLayout(web_actions)
        v.addStretch();self.layout.addWidget(hero)

        if a:self.layout.addWidget(time_card(self,a,target))

        # A configured server or pinned IP is never evidence of a live exit.
        actual=self.measured_home_exit()
        placeholder={"testing":"检测中…","stopping":"正在停止","failed":"未确认",
                     "lost":"重新检测中…","stop_failed":"未确认"}.get(self.mode,"待检测") if a else "待绑定"
        route=(a or {}).get("route","chain")
        exit_label=("订阅出口" if route=="subscription" else "家宽出口") if a else "网络出口"
        if a:
            node=("前置已选" if self.state.get("privacy",True) else self.front) if self.mode=="up" else ("固定前置" if a.get("front") else "自动前置")
            if route=="subscription":
                desc="固定节点" if a.get("front") else "自动选点"
                if self.mode=="up" and not self.state.get("privacy",True):desc=self.front
                desc+="  ·  "+("固定 IP" if a["expected"] else "本次锁定 IP")
            elif route=="residential":
                desc=protocol(a["residential"])+"  ·  无需前置"
            else:desc=protocol(a["residential"])+"  ·  "+node
            if actual and self.mode=="failed":desc="实测不符  ·  线路已拒绝"
        else:desc="绑定账号后验证"
        cards=QHBoxLayout();cards.setSpacing(16)
        for title,icon_name,color,tint,value,caption,change in [
            ("受管程序",glyph,color,tint,program,
             ("已启动" if target in self.app_open else "未启动")+"  ·  "+(WEB_BROWSERS[target]+" 独立资料" if target in WEB_BROWSERS else "独立资料目录"),
             lambda:self.isolation_details(a) if a else self.account_form()),
            (exit_label,"globe","#328269","#eaf5f0",self.home_ip(actual) if actual else placeholder,
             desc[:23]+("…" if len(desc)>23 else ""),lambda:self.account_form(existing=a))]:
            w,l=card(12)
            l.addLayout(row(label(title,"sub"),None,button("配置 IP" if title==exit_label else ("隔离详情" if a else "添加账号"),"quiet",change)))
            sym=icon_label(icon_name,color,26);sym.setFixedSize(46,46);sym.setAlignment(Qt.AlignCenter)
            sym.setStyleSheet("background:"+tint+";border-radius:12px;")
            text=QVBoxLayout();text.setSpacing(4)
            field=label(value,"section")
            if title==exit_label:
                field.setObjectName("homeExitIP")
                if actual and self.mode=="failed":field.setStyleSheet("color:#b44731;")
            if title==exit_label and actual:
                amount=row(field,self.ip_button(),None);amount.setSpacing(5);text.addLayout(amount)
            else:text.addWidget(field)
            text.addWidget(label(caption,"sub"))
            info=QHBoxLayout();info.setSpacing(13);info.addWidget(sym);info.addLayout(text);info.addStretch();l.addLayout(info);l.addSpacing(3)
            cards.addWidget(w,1)
        self.layout.addLayout(cards)
        w,v=card(11)
        heading=row(label("保护范围","section"),None)
        if a:
            checked=self.identity_reviewed(target)
            review=button("本人已核对" if checked else "登录核对","quiet",self.login_review,"lock")
            review.setObjectName("loginReview")
            review.setEnabled(not self.pending_account and self.mode not in ("stopping","stop_failed"))
            heading.addWidget(review)
        heading.addWidget(button("环境检测","quiet",lambda:self.goto(2),"scan"))
        v.addLayout(heading)
        v.addWidget(divider())
        for glyph,title,value in [
            ("route","应用网络","专用代理已启动" if self.mode=="up" else "未启动"),
            ("lock","系统级防直连","未启用")]:
            on=self.mode=="up" and glyph=="route"
            v.addLayout(row(icon_label(glyph),label(title),None,label(value,"flag" if on else "sub")))
        v.addLayout(row(icon_label("globe"),label("日常浏览器"),None,label("不接管已有标签页","sub")))
        opened=[t.title for k,t in TARGETS.items() if k in self.app_open]
        if self.mode=="up" and opened:
            v.addWidget(divider())
            apps=label("运行中    "+"  ·  ".join(opened),"sub");apps.setWordWrap(True)
            v.addLayout(row(apps,None,button("查看连接","quiet",lambda:self.goto(3),"swap")))
        self.layout.addWidget(w)

    def accounts(self):
        self.layout.addWidget(AccountDirectory(self))

    def subscriptions(self):
        self.heading("Clash 配置",button("导入订阅","primary",self.sub_form,"add"))
        if self.busy and not self.proxy_testing and not self.testing_env and not self.speed_busy:self.textcard("正在读取订阅","完成后会列出可用节点。")
        if not self.state["subscriptions"] and not self.busy:self.textcard("暂无订阅","可导入 HTTPS 订阅链接或本地 YAML，也可读取 Clash Verge 已有订阅。")
        if self.state["subscriptions"]:
            subscription_board(self)

    def settings(self):
        self.heading("设置", button("到期提醒", fn=self.reminders.open_center, ic="bell"))
        frame=QWidget()
        frame.setStyleSheet("""
            QFrame#settingsPanel {background:#fff; border:1px solid #dce4f1; border-radius:17px;}
            QLabel#settingsHeading {font-size:17px; font-weight:700; color:#192f58;}
            QLabel#settingsName {font-size:14px; font-weight:600; color:#39445b;}
            QLabel#settingsDetail {font-size:13px; color:#65738a;}
            QFrame#settingsLine {border:0; background:#e9ecf2;}
            QPushButton#scanLocal {color:#465892; background:#eff2fb; border:1px solid #dce2f2;
                border-radius:8px; padding:1px 9px; min-height:26px; font-size:12px;}
            QPushButton#scanLocal:hover {background:#e4eaf8;}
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
            ("gravity","#49738e","#e7f1f5","Antigravity",self.ag_info),
            ("globe","#3b827f","#e7f4f1","Microsoft Edge",self.edge_info),
            ("globe","#5574b2","#ebeffa","Google Chrome",self.chrome_info),
            ("layers","#7868a3","#f0ecf8","Mihomo",self.core_ok))):
            if index:line(installed)
            mark=icon_label(glyph,color,18);mark.setFixedSize(32,32);mark.setAlignment(Qt.AlignCenter)
            mark.setStyleSheet(f"background:{tint};border-radius:9px;")
            entry=QHBoxLayout();entry.setSpacing(10);entry.addWidget(mark)
            detail=QVBoxLayout();detail.setSpacing(1)
            detail.addWidget(field(title,"settingsName"));detail.addWidget(note(value or "待检测"))
            entry.addLayout(detail,1);installed.addLayout(entry)
        columns.addWidget(components,1,Qt.AlignTop)
        right=QVBoxLayout();right.setSpacing(12)
        preferences,options=panel("运行偏好")
        line(options)
        tray=Toggle("关闭主窗口后在托盘运行")
        tray.setChecked(self.state.get("background",True) and self.tray is not None);tray.setEnabled(bool(self.tray))
        tray.toggled.connect(lambda val:self.save(lambda d:d.update(background=val)))
        options.addLayout(row(field("托盘运行","settingsName"),None,tray))
        options.addWidget(note("线路运行时，关闭窗口后驻留托盘。"))
        line(options)
        timer=Choice();timer.setObjectName("settingsInterval");timer.setFixedWidth(95)
        for secs in (30,60,120,300):timer.addItem(f"{secs} 秒",secs)
        timer.setCurrentIndex(max(0,timer.findData(self.preference("interval",60))))
        timer.currentIndexChanged.connect(lambda i:self.set_preference("interval",timer.itemData(i)))
        timer.setAccessibleName("出口复测间隔");timer.setToolTip("下次启动线路时生效")
        options.addLayout(row(field("出口复测间隔","settingsName"),None,timer))
        right.addWidget(preferences)
        privacy,items=panel("隐私")
        line(items);masked=self.state.get("privacy",True)
        hide=Toggle("隐藏出口 IP 和节点名称");hide.setChecked(masked)
        hide.toggled.connect(lambda val:self.save(lambda d:d.update(privacy=val)) and self.reset_visibility())
        title=field("隐藏出口 IP 和节点名称","settingsName")
        items.addLayout(row(title,None,hide))
        line(items)
        items.addWidget(note("Clash 配置默认显示订阅原名，可在节点列表单独隐藏。"))
        items.addWidget(note("代理凭证由 Windows 加密。移除账号配置后，本机登录目录仍会保留。"))
        right.addWidget(privacy);right.addStretch()
        columns.addLayout(right,1);self.layout.addWidget(frame)
    def reset_visibility(self):
        self.mask_subscription_names = self.state["privacy"]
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
        direct=False
        if sub["source"]=="url":
            d=RefreshForm(self,sub["name"])
            try:
                if d.exec()!=QDialog.Accepted:return
                direct=d.direct.isChecked()
            finally:d.deleteLater()
        self.import_task(sub["name"],sub["source"],sub["value"],sub["id"],direct=direct)
    def import_task(self,name,source,value,sid=None,*,direct=False):
        if not self.stopped():return
        self.goto(6)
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
                apply_subscription_expiry(sub, metadata)
                apply_subscription_stats(sub, metadata)
            if self.save(apply):
                self.log(f"订阅已载入，{len(nodes)} 个节点，{len(unique_nodes(nodes))} 条独立线路。")
                self.node_view = {"sid": saved_id}
        self.task(lambda:load_nodes(source,value,metadata=metadata,direct=direct),done)
    def account_form(self,*_,existing=None):
        # A card may predate a save from a different dialog. Edit current data only.
        if existing is not None:
            existing = by_id(self.state["accounts"], existing["id"])
            if not existing:
                self.warn("账号已移除，请返回账号总览。")
                return
        other=existing is not None and existing["id"]!=self.state["selected"]
        if other:
            if self.pending_account or self.closing or self.busy or self.mode in ("stopping","stop_failed"):
                self.warn("请等待当前操作结束后再配置。");return
        elif not self.stopped():return
        state = self.state
        if not existing and self.navindex == 6:
            state = dict(state, privacy=self.node_view.get("private", self.mask_subscription_names))
        d=AccountForm(self,state,existing)
        accepted=d.exec()==QDialog.Accepted;d.deleteLater()
        if not accepted or self.closing or self.pending_account:return
        if not other and not self.stopped():return
        a=d.result_data
        def apply(state):
            if any(x["name"]==a["name"] and x["id"]!=a["id"] for x in state["accounts"]):raise ValueError("该账号名称已使用。")
            state["accounts"]=[a if x["id"]==a["id"] else x for x in state["accounts"]]
            if not existing:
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
            self.goto(7 if self.navindex == 7 or not existing else 0)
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
    def closeEvent(self,e):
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
