"""Views showing only the supervised instance, never the user's main Clash API."""
from collections import deque
from datetime import datetime
import math
import sys
import threading
from .assessment import evaluate,Review,SAMPLE_NAMES,sample_fields

from PySide6.QtCore import Qt,QPointF,QRectF
from PySide6.QtGui import QColor,QPainter,QPen,QPainterPath,QLinearGradient
from PySide6.QtWidgets import (QWidget,QFrame,QGridLayout,QLineEdit,QTableWidget,QTableWidgetItem,
    QHeaderView,QAbstractItemView,QInputDialog,QHBoxLayout,QDialog,QVBoxLayout,QPlainTextEdit)

from . import engine,checks
from .model import by_id
from .route_trends import TrendPanel
from .theme import Choice,button,card,label,row,icon_label,divider,search_box


_SITE_BUTTONS=(("IP 综合","globe"),("Claude 专项","app"),("Ping0","pulse"),
               ("浏览器环境","box"),("IPPure","globe"),("WebRTC","scan"))


def volume(value):
    v=max(0,float(value))
    for unit in ("B","KB","MB","GB","TB"):
        if v<1024 or unit=="TB":return f"{v:.0f} B" if unit=="B" else f"{v:.1f} {unit}"
        v/=1024


_DOWN, _UP = "#5064d9", "#13947f"


def _icon_tile(glyph, ink, tint):
    item = icon_label(glyph, ink, 18)
    item.setFixedSize(34, 34)
    item.setAlignment(Qt.AlignCenter)
    item.setStyleSheet(f"background:{tint};border:0;border-radius:10px;")
    return item


def _fact(title, value, name=None):
    tile = QFrame()
    tile.setObjectName("networkFact")
    tile.setStyleSheet("QFrame#networkFact {background:#f5f7fd;border:1px solid #e4e9f3;border-radius:11px;}")
    box = QVBoxLayout(tile)
    box.setContentsMargins(13, 9, 13, 9)
    box.setSpacing(4)
    box.addWidget(label(title, "sub"))
    value = label(value, "value")
    if name:value.setObjectName(name)
    value.setWordWrap(True)
    box.addWidget(value)
    return tile


def _number_line(number, unit):
    line=QHBoxLayout();line.setSpacing(6)
    line.addWidget(number,0,Qt.AlignBaseline)
    line.addWidget(unit,0,Qt.AlignBaseline)
    line.addStretch()
    return line


class Traffic(QWidget):
    def __init__(self,history):
        super().__init__()
        self.history=history
        self.setMinimumHeight(128);self.setMaximumHeight(420)
        self.setToolTip("每个点表示专用内核在采样间隔内的平均速率。时间以最新采样为基准。\n流量按 1 KB = 1024 B 换算。")

    def paintEvent(self,event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            data=list(self.history)
            if not data:
                p.setPen(QPen(QColor("#e8edf6"),1))
                for i in (1,2,4,5):
                    y=round(self.height()*i/6)+.5
                    p.drawLine(QPointF(2,y),QPointF(self.width()-2,y))
                p.setPen(QColor("#68758b"))
                p.drawText(self.rect(),Qt.AlignCenter,"等待流量采样")
                return

            # Work in real elapsed time. Legacy two-value samples have only an index.
            timed=all(len(d)>=3 for d in data) and all(a[2]<b[2] for a,b in zip(data,data[1:]))
            axis=[d[2] for d in data] if timed else list(range(len(data)))
            span=axis[-1]-axis[0]
            peak=max(max(d[:2]) for d in data)
            factor,unit=1,"B/s"
            for candidate in ("KB/s","MB/s","GB/s","TB/s"):
                if peak<factor*1024:break
                factor*=1024;unit=candidate
            raw=max(1.,peak/factor*1.04/3)
            base=10**math.floor(math.log10(raw))
            tick=next(k*base for k in (1,1.25,1.5,2,2.5,3,4,5,6,8,10) if k*base>=raw)
            ceiling=3*tick*factor
            font=p.font();font.setPixelSize(11);p.setFont(font)
            scale=[f"{i*tick:g} {unit}" if i else "0" for i in range(4)]
            left=max(p.fontMetrics().horizontalAdvance(t) for t in scale)+12
            right=self.width()-7;top=10;bottom=self.height()-25
            width=max(1,right-left);height=bottom-top
            for i,text in enumerate(scale):
                y=round(bottom-height*i/3)+.5
                p.setPen(QPen(QColor("#e8edf6" if i else "#d9e1ef"),1))
                p.drawLine(QPointF(left,y),QPointF(right,y))
                p.setPen(QColor("#68758b"))
                p.drawText(QRectF(0,y-9,left-12,18),Qt.AlignRight|Qt.AlignVCenter,text)

            count=min(4,len(data)-1)
            for i in range(count+1):
                idx=round((len(data)-1)*i/max(1,count))
                rel=(i/count if timed else idx/max(1,len(data)-1)) if count else 1
                x=left+width*rel
                if timed:
                    seconds=span*(1-rel)
                    txt="最新" if i==count else (f"{seconds:.1f}".rstrip("0").rstrip(".")+" 秒前")
                else:
                    txt=f"采样 {idx+1}"
                box=QRectF(max(left,min(right-88,x-44)),bottom+5,88,18)
                align=Qt.AlignRight if i==count else Qt.AlignLeft if i==0 else Qt.AlignHCenter
                p.drawText(box,align|Qt.AlignVCenter,txt)

            curves=[]
            for column,color in enumerate((_DOWN,_UP)):
                pts=[QPointF(right-width*(axis[-1]-t)/span if span else right,
                             bottom-height*max(0,d[column])/ceiling) for d,t in zip(data,axis)]
                line=QPainterPath(pts[0])
                for start,end in zip(pts,pts[1:]):
                    dx=(end.x()-start.x())*.32
                    line.cubicTo(start.x()+dx,start.y(),end.x()-dx,end.y(),end.x(),end.y())
                fill=QPainterPath(line)
                fill.lineTo(pts[-1].x(),bottom);fill.lineTo(pts[0].x(),bottom);fill.closeSubpath()
                gradient=QLinearGradient(0,top,0,bottom)
                ink=QColor(color);ink.setAlpha(43 if column==0 else 34);gradient.setColorAt(0,ink)
                ink.setAlpha(3);gradient.setColorAt(1,ink)
                p.fillPath(fill,gradient)
                curves.append((line,pts[-1],QColor(color)))
            for line,end,color in curves:
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(color,2.15,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin))
                p.drawPath(line)
                p.setPen(QPen(QColor("#FFFFFF"),1.5));p.setBrush(color);p.drawEllipse(end,3.6,3.6)


def table(headings):
    t=QTableWidget(0,len(headings));t.setHorizontalHeaderLabels(headings)
    t.setSelectionBehavior(QAbstractItemView.SelectRows);t.setSelectionMode(QAbstractItemView.SingleSelection)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers);t.verticalHeader().hide()
    t.setShowGrid(False);t.verticalHeader().setDefaultSectionSize(36)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    t.setMinimumHeight(238);return t


class NetworkPanels:
    def setup_panels(self):
        self.history=deque(maxlen=30);self.speed_cancel=threading.Event();self.speed_busy=False
        self.reset_metrics();self.testing_env=False;self.filter_text="";self.conn_kind="全部"
    def reset_metrics(self):
        self.speed_cancel.set();self.speed_result={};self.manual={}
        self.sample_bindings={}
        self.sample_target="inline"
        self.metrics_scope=None
        self.metrics={};self.metrics_stamp=None;self.history.clear();self.last_env=[];self.env_time=""
        self.check_epoch=getattr(self,"check_epoch",0)+1
    def route_scope(self):
        if (self.mode!="up" or self.closing or self.pending_account or self.route_token is None
                or not self.account_id or self.state["selected"]!=self.account_id
                or type(self.exit_generation) is not int or self.exit_generation<1
                or type(self.port) is not int or not 0<self.port<=65535 or not self.session.active):
            return None
        return self.route_token,self.exit_generation,self.port,self.account_id
    def metrics_event(self,event,d):
        scope=self.route_scope()
        if (not scope or type(d.get("port")) is not int or d["port"]!=self.port
                or type(d.get("generation")) is not int or d["generation"]!=self.exit_generation):return
        if scope!=self.metrics_scope:
            self.metrics_scope=scope
            self.metrics={};self.metrics_stamp=None;self.history.clear()
        if event=="snapshot_unavailable":
            self.metrics={};self.metrics_stamp=None;self.history.clear()
        else:
            now=d["stamp"];out=d["payload"]
            if self.metrics_stamp is not None:
                if now<=self.metrics_stamp:return
                elapsed=now-self.metrics_stamp
                self.history.append(tuple(max(0,out.get(k,0)-self.metrics.get(k,0))/elapsed
                                          for k in ("downloadTotal","uploadTotal"))+(now,))
            self.metrics=out;self.metrics_stamp=now
        if self.navindex==0 and hasattr(self,"refresh_home_stats"):self.refresh_home_stats()
        if self.navindex==1:self.update_overview()
        if self.navindex==3:self.refresh_table()
        if self.navindex==4 and not self.active_rules and self.metrics.get("rules"):self.draw()
    def overview(self):
        self.layout.setSpacing(12)
        self.heading("概览",button("运行记录",fn=self.log_dialog))
        grid=QHBoxLayout();grid.setSpacing(12);self.summaries=[];self.summary_units=[]
        for name,glyph,color,tint in (("下载总量","download",_DOWN,"#edf0ff"),("上传总量","upload",_UP,"#e6f7f3"),("活动连接","link","#7861bc","#f2eefe")):
            w,v=card(3);v.setContentsMargins(16,12,16,12)
            val=label("—","metric");unit=label("","sub")
            number=QVBoxLayout();number.setSpacing(1)
            number.addWidget(label(name,"sub"));number.addLayout(_number_line(val,unit))
            metric=QHBoxLayout();metric.setSpacing(12)
            metric.addWidget(_icon_tile(glyph,color,tint));metric.addLayout(number,1);v.addLayout(metric)
            self.summaries.append(val);self.summary_units.append(unit);grid.addWidget(w,1)
        self.layout.addLayout(grid)
        w,v=card(9);v.setContentsMargins(18,15,18,10)
        heading=row(label("实时流量","section"),None)
        self.rates=label("","value");self.up_rate=label("","value")
        for name,glyph,color,rate in (("下载","download",_DOWN,self.rates),("上传","upload",_UP,self.up_rate)):
            heading.addSpacing(5)
            legend=row(icon_label(glyph,color,16),label(name,"sub"),rate);legend.setSpacing(5)
            heading.addLayout(legend)
        v.addLayout(heading)
        self.chart=Traffic(self.history)
        v.addWidget(self.chart,1);self.layout.addWidget(w,1)
        self.route_trend=TrendPanel(self._trend_account())
        self.layout.addWidget(self.route_trend)
        w,v=card(8);v.setContentsMargins(18,12,18,14)
        test=button("取消测速" if self.speed_busy else "一键测速","secondary",self.test_speed,"pulse")
        test.setEnabled(self.speed_busy or (self.mode=="up" and self.session.active and not self.busy))
        v.addLayout(row(_icon_tile("pulse","#635dad","#eeecfb"),label("线路测速","section"),None,test))
        if self.speed_result:
            r=QHBoxLayout();r.setSpacing(12)
            for k,name,unit in [("latency_ms","响应","ms"),("download_mbps","下载","Mbps"),("upload_mbps","上传","Mbps")]:
                value=self.speed_result.get(k)
                r.addWidget(_fact(name,f"{value:.1f} {unit}" if value is not None else "未测得"),1)
            v.addLayout(r)
        else:v.addWidget(label("测速中…" if self.speed_busy else "通过当前专用线路测试下载、上传和响应时间。","sub"))
        self.layout.addWidget(w)
        w,v=card(7);v.setContentsMargins(18,10,18,14)
        v.addLayout(row(label("当前线路","section"),None,button("查看连接","quiet",lambda:self.goto(3),"swap")))
        a=self._trend_account();info=QHBoxLayout();info.setSpacing(12)
        for k,val in [("账号",a["name"] if a else "未选择"),("本地端口",f"127.0.0.1:{self.port}" if self.port else "未启动"),
                      ("最近一次双点核验",self.last_check if self.mode=="up" else "未验证")]:
            field=QVBoxLayout();field.setSpacing(3);field.addWidget(label(k,"sub"))
            value=label(val or "—","value")
            if k=="最近一次双点核验":
                self.overview_check_time=value
                value.setObjectName("overviewCheckTime")
            if k=="账号" and val:
                value.setToolTip(val);value.setText(value.fontMetrics().elidedText(val,Qt.ElideRight,155))
            field.addWidget(value);info.addLayout(field,1)
        v.addLayout(info)
        self.layout.addWidget(w);self.update_overview()
    def test_speed(self):
        if self.speed_busy:self.speed_cancel.set();return
        scope=self.route_scope()
        if not scope or self.busy:return
        session=self.session
        def current():return session.is_verified(scope[1],scope[2])
        epoch=self.check_epoch;port=self.port
        if not self.ask("将通过当前线路从 LibreSpeed 下载约 5 MiB，并上传约 1 MiB 随机数据。开始测速？"):return
        if scope!=self.route_scope() or self.busy or self.check_epoch!=epoch or not current():return
        from .speed import measure
        cancel=threading.Event()
        self.speed_cancel=cancel;self.speed_busy=True;self.speed_result={}
        def done(result):
            if cancel.is_set() or self.check_epoch!=epoch or scope!=self.route_scope() or not current():return
            self.speed_result=result
            self.log("测速结束。" if any(v is not None for v in result.values()) else "测速未能获取有效样本。")
        self.task(lambda:measure(port,cancel,current=current),done)
    def _trend_account(self):
        a = self.selected()
        if a and getattr(self, "discreet", False):
            return dict(a, name=self.display_owner(a["id"], a["name"]))
        return a

    def update_overview(self):
        self.route_trend.set_account(self._trend_account())
        self.overview_check_time.setText((self.last_check or "—") if self.mode=="up" else "未验证")
        m=self.metrics
        totals=[volume(m.get(k,0)).split(" ",1) for k in ("downloadTotal","uploadTotal")]
        totals.append((str(len(m.get("connections",[]))),"条"))
        for number,unit,(n,u) in zip(self.summaries,self.summary_units,totals):
            number.setText(n if m else "—");unit.setText(u if m else "")
        for index,rate in enumerate((self.rates,self.up_rate)):
            rate.setText(f"{volume(self.history[-1][index])}/s" if self.history else "—")
        self.chart.update()
    def log_dialog(self):
        d=QDialog(self);d.setWindowTitle("运行记录");d.resize(610,420);v=QVBoxLayout(d)
        log=QPlainTextEdit();log.setReadOnly(True);log.setPlainText("\n".join(t+"   "+s for t,s in self.logs))
        v.addWidget(log);v.addLayout(row(button("导出记录",fn=self.export),None,button("完成","primary",d.accept)));d.exec();d.deleteLater()

    def invalidate_sample(self,target):
        self.manual.pop(target,None)
        self.sample_bindings.pop(target,None)
    def sample_binding(self,target):
        if self.navindex!=2 or target!=self.sample_target:return None
        return self._current_binding(target)
    def expire_samples(self):
        changed=False
        for target,binding in list(self.sample_bindings.items()):
            if binding!=self._current_binding(target):
                self.invalidate_sample(target)
                if target==self.sample_target:changed=True
        return changed
    def _current_binding(self,target):
        scope=self.route_scope()
        instance=self.window_instances.get(target)
        if (not scope or not self.actual or target not in SAMPLE_NAMES
                or (target!="inline" and (target not in self.app_open or instance is None))
                or not self.session.is_verified(self.exit_generation,self.port)):
            return None
        visible=self.session.window_snapshot(self.exit_generation,self.port,target,instance) if instance else None
        if instance and not visible:return None
        return scope,self.check_epoch,instance,visible
    def environment(self, *, sites=False):
        from .webcheck import INLINE_SITES
        scope=self.route_scope()
        connected=bool(scope and self.actual and self.session.is_verified(scope[1],scope[2]))
        verify=button("检查出口 IP" if connected else "验证线路","secondary",self.check_exit,"refresh")
        verify.setEnabled(self.can_probe_exit(self.state["selected"]))
        if not self.selected():
            verify=button("添加账号",fn=self.account_form,ic="add")
        if sites:
            self.expire_samples()
            w,v=card(14)
            if sys.platform == "darwin":
                from PySide6.QtWidgets import QApplication
                v.addLayout(row(label("在受管浏览器中检测","section"),None,verify))
                tip = label("复制检测网址，粘贴到已验证线路的受管浏览器。检测站可看到该窗口的出口 IP 和浏览器信息。","sub")
                tip.setWordWrap(True)
                v.addWidget(tip)
                grid=QGridLayout()
                for i,(name,glyph) in enumerate(_SITE_BUTTONS):
                    address = INLINE_SITES[i][1]
                    def copy_site(_, url=address):
                        QApplication.clipboard().setText(url)
                        tip.setText("已复制 " + url + "，请粘贴到受管窗口，返回「检测结果」记录该窗口的样本。")
                    action=button("复制 " + name,fn=copy_site,ic=glyph)
                    action.setToolTip(address)
                    grid.addWidget(action,i//3,i%3)
                v.addLayout(grid)
                self.layout.addWidget(w)
                return
            v.addLayout(row(label("内嵌网页检测","section"),None,verify))
            note=label("检测站会看到线路出口 IP 和内嵌浏览器信息。结果仅代表内嵌网页。" if connected else
                       "先启动线路并验证出口，再选择检测网站。结果仅代表内嵌网页。","sub")
            note.setWordWrap(True);v.addWidget(note)
            grid=QGridLayout();grid.setSpacing(10)
            for i,(name,glyph) in enumerate(_SITE_BUTTONS):
                b=button(name,fn=lambda checked=False,ix=i:scope and scope==self.route_scope() and
                         self.session.is_verified(scope[1],scope[2]) and self.site(ix),ic=glyph)
                b.setObjectName("diagnosticSite")
                b.setStyleSheet("QPushButton#diagnosticSite {text-align:left;padding:13px 15px;"
                                "border:1px solid #dce3f3;border-radius:10px;background:#f5f7fd;color:#324775;}"
                                "QPushButton#diagnosticSite:hover {background:#e9eefb;border-color:#9aabdc;}"
                                "QPushButton#diagnosticSite:focus {border-color:#465eda;}"
                                "QPushButton#diagnosticSite:pressed {background:#dce6ff;border-color:#8296d2;}"
                                "QPushButton#diagnosticSite:disabled {background:#f5f6fa;color:#727d90;border-color:#e3e7f0;}")
                b.setToolTip(INLINE_SITES[i][1]);b.setEnabled(connected)
                grid.addWidget(b,i//3,i%3)
            for i in range(3):grid.setColumnStretch(i,1)
            v.addLayout(grid)
            self.layout.addWidget(w)
            self._sample_card("inline", sites=True)
            return
        picker=Choice();picker.setObjectName("sampleTarget");picker.setAccessibleName("受测窗口")
        for key,name in SAMPLE_NAMES.items():
            if key=="inline" and sys.platform == "darwin":
                continue
            if key=="inline" or (connected and key in self.app_open and key in self.window_instances):
                picker.addItem(name,key)
        if not picker.count():
            picker.addItem("暂无受管窗口","inline")
        if picker.findData(self.sample_target)<0:self.sample_target=picker.itemData(0)
        picker.setCurrentIndex(picker.findData(self.sample_target));picker.setEnabled(picker.count()>1)
        def choose(index):
            if index<0 or self.navindex!=2 or self.scroll.widget().findChild(Choice,"sampleTarget") is not picker:return
            self.sample_target=picker.itemData(index);self.draw()
        picker.currentIndexChanged.connect(choose)
        self.expire_samples()
        sample=self.manual.get(self.sample_target,{})
        w,v=card(10);title,summary=evaluate(self.last_env,sample,connected,self.sample_target)
        accent,tint=(("#a64f3d","#fff0e9") if "异常" in title else ("#926321","#fff3de") if "未验证" in title else ("#267966","#e3f4ed") if connected else ("#525fa4","#eaf0ff"))
        controls=row(label("受测窗口","sub"),picker)
        picker.setMaximumWidth(320)
        controls.addStretch()
        controls.addWidget(verify)
        controls.setStretch(1,1);v.addLayout(controls)
        note=label(summary,"sub");note.setWordWrap(True)
        status_line=row(_icon_tile("scan",accent,tint),label(title,"section"),note)
        status_line.setStretch(2,1);v.addLayout(status_line)
        facts=QHBoxLayout();facts.setSpacing(9)
        for k,val in [("公网 IPv4",self.ip_text(self.actual) if connected else "未验证"),
                      ("独立探测点","  /  ".join(self.probe_names) or "未验证")]:
            facts.addWidget(_fact(k,val),1)
        facts.addWidget(_fact("受管进程采样",self.socket_status(),"socketHealth"),1)
        v.addLayout(facts);self.layout.addWidget(w)
        w,v=card(11)
        summary=self.env_time
        if self.last_env:
            passed=sum(item["status"]=="ok" for item in self.last_env)
            summary=f"{passed} / {len(self.last_env)} 项通过    {self.env_time}"
        v.addLayout(row(label("本机与专用代理","section"),None,label(summary,"sub")))
        if not self.last_env:
            if self.testing_env:v.addWidget(label("正在检测，请稍候…","sub"))
            if not self.testing_env:
                planned=QHBoxLayout();planned.setSpacing(9)
                for title,items in (("本机","应用 · Mihomo 内核"),("系统网络","系统代理 · TUN 网卡"),
                                    ("专用代理","端口 · DoH · IPv6")):
                    planned.addWidget(_fact(title+" · 待检测",items),1)
                v.addLayout(planned)
        else:v.addWidget(divider())
        for item in self.last_env:
            status=item["status"]
            badge=label({"ok":"通过","fail":"异常","warn":"注意","unknown":"未验证"}.get(status,"未验证"),"flag")
            badge.setAlignment(Qt.AlignCenter);badge.setFixedWidth(64)
            if status!="ok":badge.setStyleSheet({"warn":"background:#fff2df;color:#895b1e","fail":"background:#fbe9e4;color:#ae422a"}.get(status,"background:#f1f1ef;color:#696b66"))
            name=label(item["name"],"value");name.setFixedWidth(137);name.setWordWrap(True)
            detail=label(item["detail"],"sub");detail.setWordWrap(True)
            r=row(name,detail,badge);r.setStretch(1,1);v.addLayout(r)
        self.layout.addWidget(w)
        if sys.platform != "darwin" or self.sample_target != "inline":
            self._sample_card(self.sample_target)

    def _sample_card(self,target,*,sites=False):
        def record():
            if sites:
                self.sample_target="inline"
            self.review()
        w,v=card(10)
        v.addLayout(row(label("窗口样本","section"),label(SAMPLE_NAMES[target],"sub"),None,
                        button("判定标准与记录","quiet",record,"list")))
        sample=self.manual.get(target,{})
        results=QGridLayout();results.setSpacing(9)
        for i,field in enumerate(sample_fields(target)):
            value={"ok":"符合预期","fail":"异常"}.get(sample.get(field),"未验证")
            results.addWidget(_fact(field,value),0,i)
            results.setColumnStretch(i,1)
        v.addLayout(results)
        if sites:
            note=label("对照线路出口核实公网 IPv4、WebRTC、DNS 路径和公网 IPv6。这里只记录内嵌网页的观测结果。","sub")
            note.setWordWrap(True);v.addWidget(note)
        self.layout.addWidget(w)
    def review(self):
        dlg=Review(self)
        if dlg.exec()==QDialog.Accepted and dlg.binding and dlg.binding==self.sample_binding(dlg.target):
            self.manual[dlg.target]=dlg.result_data
            self.sample_bindings[dlg.target]=dlg.binding
            self.log("已记录"+SAMPLE_NAMES[dlg.target]+"的检测结果，不保留输入地址。");self.draw()
        dlg.deleteLater()
    def site(self,index):
        if (self.mode=="up" and self.session.active and type(index) is int
                and 0<=index<len(_SITE_BUTTONS)):
            self.sample_target="inline"
            self.show_inline(index)
    def run_env(self):
        if self.busy or self.pending_account or self.closing or self.mode in ("stopping","stop_failed"):return
        scope=self.route_scope()
        session=self.session
        def current():return not scope or session.is_verified(scope[1],scope[2])
        if self.mode=="up" and (not scope or not current()):return
        port=scope[2] if scope else None
        epoch=self.check_epoch;self.testing_env=True
        def done(results):
            if (self.check_epoch!=epoch or self.route_scope()!=scope or not current()
                    or self.preference("target","desktop")!=target):return
            self.last_env=results;self.env_time=datetime.now().strftime("%H:%M:%S")
            self.log("环境检测完成，共 "+str(len(results))+" 项。")
        target=self.preference("target","desktop")
        self.task(lambda:checks.run_checks(port,target,current=current),done)
    def connections(self):
        scope=self.route_scope()
        reload=button("刷新",fn=lambda:scope and scope==self.route_scope() and self.poll_connections(),ic="refresh")
        reload.setEnabled(bool(scope))
        w,v=card()
        v.addLayout(row(label("连接","section"),None,reload))
        if getattr(self,"discreet",False):self.filter_text=""
        self.find_conn=search_box();self.find_conn.setPlaceholderText("搜索目标或命中规则");self.find_conn.setText(self.filter_text)
        self.net_filter=Choice();self.net_filter.addItems(["全部","TCP","UDP"]);self.net_filter.setCurrentText(self.conn_kind)
        self.conn_table=table(["目标","协议","命中规则","下载","上传"])
        current=self.conn_table
        self.end_conn=button("断开选中",fn=lambda:current is self.conn_table and self.disconnect_selected())
        v.addLayout(row(self.find_conn,self.net_filter,self.end_conn))
        self.conn_table.horizontalHeader().setSectionResizeMode(0,QHeaderView.Stretch)
        for i,sz in [(1,70),(2,117),(3,90),(4,90)]:
            self.conn_table.horizontalHeader().setSectionResizeMode(i,QHeaderView.Fixed);self.conn_table.setColumnWidth(i,sz)
        self.conn_table.setMinimumHeight(150);v.addWidget(self.conn_table,1)
        self.conn_summary=label("","sub");v.addWidget(self.conn_summary);self.layout.addWidget(w,1)
        self.conn_table.itemSelectionChanged.connect(lambda:self.end_conn.setEnabled(bool(self.conn_table.selectedItems())))
        self.find_conn.textChanged.connect(self.refresh_table);self.net_filter.currentTextChanged.connect(self.refresh_table)
        self.refresh_table()
    def poll_connections(self):
        if not self.route_scope():return
        try:self.session.request("refresh",generation=self.exit_generation)
        except ValueError:self.log("线路已变化，请稍后刷新。")
    def refresh_table(self,*_):
        t=self.conn_table
        self.filter_text=self.find_conn.text();self.conn_kind=self.net_filter.currentText()
        current=t.item(t.currentRow(),0);chosen=current.data(Qt.UserRole) if current and t.selectedItems() else None
        t.setRowCount(0);self.end_conn.setEnabled(False)
        for c in self.metrics.get("connections",[]):
            proto=c["network"].upper()
            if self.conn_kind not in ["全部",proto]:continue
            host=c["host"] or "未知目标"
            discreet=getattr(self,"discreet",False)
            if discreet:host="已隐藏目标"
            elif self.state.get("privacy",True) and (":" in host or host.replace(".","").isdigit()):host="已隐藏 IP"
            rule=c["rule"] or "—"
            if self.filter_text.casefold() not in (host+" "+rule).casefold():continue
            i=t.rowCount();t.insertRow(i)
            for j,val in enumerate([host,proto,rule,volume(c["download"]),volume(c["upload"])]):
                cell=QTableWidgetItem(val);cell.setData(Qt.UserRole,(self.metrics_scope,c["id"]))
                cell.setToolTip(val if discreet else val+"   "+" → ".join(c.get("chains",[])))
                t.setItem(i,j,cell)
            if (self.metrics_scope,c["id"])==chosen:t.selectRow(i)
        t.setMaximumHeight(max(150, 46 + 36*t.rowCount()))
        self.conn_summary.setText(f"专用内核 · {t.rowCount()} 条连接" if self.metrics else
            ("等待内核返回连接表" if self.mode=="up" else "线路未启动"))
        panel=t.parentWidget()
        panel.ensurePolished()
        panel.setMaximumHeight(panel.layout().minimumSize().height()-t.minimumHeight()+t.maximumHeight())
    def disconnect_selected(self):
        scope=self.route_scope()
        item=self.conn_table.item(self.conn_table.currentRow(),0)
        if not scope or scope!=self.metrics_scope or not item or not item.isSelected():return
        source,ident=item.data(Qt.UserRole)
        if source!=scope:return
        try:self.session.request(("disconnect",self.port,ident),generation=self.exit_generation)
        except ValueError:self.log("线路或连接已变化，请刷新后重试。")

    def rules(self):
        a=self.selected();add=button("添加拦截","primary",self.add_block,"add")
        add.setEnabled(bool(a) and not self.session.active)
        w,v=card();self.active_rules=self.metrics.get("rules",[])
        v.addLayout(row(label("规则匹配顺序","section"),label("内核实读" if self.active_rules else "配置预览","flag"),None,add))
        rules=self.active_rules
        if not rules and a:
            final="Subscription" if a.get("route","chain")=="subscription" else "Residential"
            rules=([dict(type="Network",payload="UDP",proxy="REJECT"),dict(type="IP-CIDR6",payload="::/0",proxy="REJECT")]+
                   [dict(type="域名",payload=h,proxy="REJECT") for h in a.get("blocked",[])]+
                   [dict(type="Match",payload="",proxy=final)])
        if not rules:v.addWidget(label("选择账号后可查看规则顺序。","sub"))
        for i,r in enumerate(rules,1):
            key=r["type"].lower().replace("-","")
            desc={"network":"公网 UDP / QUIC","ipcidr6":"IPv6 目标","match":"其余请求"}.get(key,r["payload"] or r["type"])
            if r["payload"]=="::/0":desc="IPv6 目标"
            dest={"REJECT":"拒绝","Residential":"家宽出口","Subscription":"订阅节点出口"}.get(r["proxy"],r["proxy"])
            if i>1:

                v.addWidget(divider())
            tag=label(dest,"flag")
            if dest=="拒绝":tag.setStyleSheet("background:#faeee8;color:#ac5035")
            if getattr(self,"discreet",False) and r["payload"] and r["payload"]!="::/0":
                desc="已隐藏规则内容"
            rule=label(desc,"value");rule.setWordWrap(True)
            v.addLayout(row(label(f"{i:02d}","muted"),8,rule,None,tag))
        self.layout.addWidget(w)
        w,v=card();v.addWidget(label("本账号拦截域名","section"))
        if not a or not a.get("blocked"):v.addWidget(label("未添加自定义规则" if a else "请先配置一个账号。","sub"))
        for host in (a or {}).get("blocked",[]):
            b=button("移除","quiet",lambda _,x=host:self.change_block(x,False))
            b.setEnabled(not self.session.active and not getattr(self,"discreet",False))
            name=label("已隐藏域名" if getattr(self,"discreet",False) else host);name.setWordWrap(True)
            v.addLayout(row(name,None,b))
        if self.session.active:v.addWidget(label("停止线路后可编辑规则。","sub"))
        self.layout.addWidget(w)
    def add_block(self):
        text,ok=QInputDialog.getText(self,"添加拦截","输入完整域名，或使用 *.example.org 覆盖根域和子域")
        if ok and text:self.change_block(text.strip(),True)
    def change_block(self,domain,add):
        a=self.selected()
        if not a or not self.stopped():return
        old=a.get("blocked",[])
        try:new=engine.normalize_blocked(old+[domain] if add else [v for v in old if v!=domain])
        except engine.EngineError as e:self.warn(str(e));return
        def apply(state):
            account = by_id(state["accounts"], a["id"])
            if account.get("blocked", []) != new:
                account.pop("exit_check", None)
                account.pop("route_samples", None)
                account["blocked"] = new
        if self.save(apply):
            self.draw()
