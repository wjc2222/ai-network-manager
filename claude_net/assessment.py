"""Evidence is scoped to the current dedicated route, never an account safety score."""
from ipaddress import ip_address
import re
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QFrame,QLineEdit,QMessageBox
from .targets import TARGETS
from .theme import Choice, label,button,row,icon_label


SAMPLE_NAMES={"inline":"内嵌网页",**{key:target.title for key,target in TARGETS.items()}}


def sample_fields(target):
    native=target in ("desktop","antigravity")
    return ("应用出口" if native else "网站出口","WebRTC","DNS 路径","公网 IPv6")


def observed(text,expected):
    values=set()
    for part in re.split(r"[\s,，;；]+",text.strip()):
        if not part:continue
        try:ip=ip_address(part)
        except ValueError:raise ValueError("仅填写检测页给出的 IP，多个地址用空格分隔。") from None
        ip=getattr(ip,"ipv4_mapped",None) or ip
        if ip.is_global and not ip.is_multicast:values.add(str(ip))
    return "unknown" if not values else "ok" if values=={expected} else "fail"


def evaluate(rows,manual,connected=False,target="inline"):
    observations={x["name"]:x["status"] for x in rows}
    if not connected:return "待验证","当前线路的出口尚未核实。"
    required=sample_fields(target)
    fail=[k for k in required if manual.get(k)=="fail"]
    if fail:return "发现出口异常","、".join(fail)+" 与预期不符。请停止线路并复核。"
    bad=[k for k,v in observations.items() if v=="fail"]
    if bad:return "检测异常","、".join(bad)+" 未通过，需排查。"
    missing=[k for k in required if manual.get(k)!="ok"]
    for k in ("专用端口","DoH 解析"):
        if observations.get(k)!="ok":missing.append(k)
    if missing:return "仍有未验证项","待核实"+"、".join(missing)+"。"
    return "已核对本次样本","结果仅代表所选窗口的本次样本，其他窗口及系统网络仍需单独核实。"


class Review(QDialog):
    def __init__(self,parent):
        super().__init__(parent)
        self.target=parent.sample_target
        self.binding=parent.sample_binding(self.target)
        self.fields=sample_fields(self.target)
        native=self.target in ("desktop","antigravity")
        self.setObjectName("evidenceReview")
        self.setWindowTitle("判定标准与记录")
        self.resize(766,500)
        self.setStyleSheet("""
            QDialog#evidenceReview {background:#f1f3f8;}
            QFrame#criteria, QFrame#sample {background:white; border:1px solid #dde2ed; border-radius:15px;}
            QFrame#criteria {background:#f9faff;}
            QFrame#reviewLine {background:#e3e7f0; border:0;}
            QLabel#reviewTitle {color:#202b43; font-size:22px; font-weight:700;}
            QLabel#columnTitle {color:#25344e; font-size:16px; font-weight:700;}
            QLabel#criterion {color:#404e69; font-size:13px; font-weight:650;}
            QLabel#manualDetail {color:#5c6b81; font-size:12px;}
            QLabel#manualScope {color:#4e5b74; background:#eaf0fa; border-radius:7px;
                font-size:12px; padding:7px 8px;}
            QLineEdit#manualIp, QComboBox#manualChoice {
                background:#f8f9fc; color:#2f3c54; border:1px solid #d7deea;
                border-radius:8px; min-height:25px; padding:3px 8px; font-size:13px;}
            QLineEdit#manualIp:focus, QComboBox#manualChoice:focus {background:white; border-color:#8192cf;}
            QPushButton#reviewSave {background:#475a99; border:1px solid #41558e; color:#fff;
                border-radius:9px; font-weight:600;}
            QPushButton#reviewSave:hover {background:#384978;}
            QPushButton#reviewSave:focus {border-color:#233872;}
            QPushButton#reviewSave:pressed {background:#293867;}
            QPushButton#reviewSave:disabled {background:#e3e6ee; color:#788296; border:1px solid #d8dce7;}
        """)
        def item(text,name,wrap=False):
            w=label(text);w.setObjectName(name);w.setWordWrap(wrap);return w
        def column(name,title,glyph,ink,tint):
            w=QFrame();w.setObjectName(name)
            v=QVBoxLayout(w);v.setContentsMargins(17,15,17,15);v.setSpacing(7)
            mark=icon_label(glyph,ink,17);mark.setFixedSize(28,28);mark.setAlignment(Qt.AlignCenter)
            mark.setStyleSheet(f"background:{tint};border-radius:8px;")
            v.addLayout(row(mark,item(title,"columnTitle"),None))
            v.addSpacing(3)
            line=QFrame();line.setObjectName("reviewLine");line.setFixedHeight(1);v.addWidget(line);v.addSpacing(3)
            return w,v
        outer=QVBoxLayout(self);outer.setContentsMargins(20,18,20,16);outer.setSpacing(13)
        outer.addWidget(item("环境判定 · "+SAMPLE_NAMES[self.target],"reviewTitle"))
        body=QHBoxLayout();body.setSpacing(12)
        criteria,methods=column("criteria","判定标准","shield","#596aa9","#e6eafb")
        sample,results=column("sample","本次实测结果","list","#467776","#e6f2ee")
        body.addWidget(criteria,1);body.addWidget(sample,1);outer.addLayout(body,1)
        account=parent.selected() or {}
        unpinned=account.get("route","chain")=="subscription" and not account.get("expected")
        exit_rule=("首次由两个独立探测点确认同一公网 IPv4，锁定为本次出口。后续复测须一致。" if unpinned
                   else "两个独立探测点均须匹配账号的预期公网 IPv4。")
        for key,detail in [
            (self.fields[0],exit_rule+"实测出口须与其一致。"),
            ("WebRTC","出现其他公网 IP 时需排查。只有私网地址、mDNS、空值或报错时，记为未验证。"),
            ("DNS 路径","递归服务器地址可与网页出口不同。DoH 成功后，仍须核对是否有查询直连运营商。"),
            ("公网 IPv6","本线路只使用 IPv4。观察到公网 IPv6 时需排查。")]:
            pair=QVBoxLayout();pair.setSpacing(2)
            pair.addWidget(item(key,"criterion"));pair.addWidget(item(detail,"manualDetail",True))
            methods.addLayout(pair)
        methods.addStretch()
        scope=("仅填该应用进程的独立观测。无法核实的项目留空，浏览器结果不能代填。" if native else
               "仅填内嵌检测页的结果，不能据此判断受管浏览器或桌面端。" if self.target=="inline" else
               "仅填所选受管窗口的实测结果。内嵌网页、其他账号和浏览器的结果不能代填。")
        methods.addWidget(item(scope,"manualScope",True))
        self.inputs=[]
        for k in self.fields[:2]:
            edit=QLineEdit();edit.setObjectName("manualIp");edit.setAccessibleName(k)
            edit.setPlaceholderText("实测公网 IP，未测留空");edit.setEchoMode(QLineEdit.PasswordEchoOnEdit)
            title=item(k,"criterion");title.setBuddy(edit);results.addWidget(title);results.addWidget(edit);self.inputs.append(edit)
        for key,opts in [("DNS 路径",["未验证","已核实符合预期","确认存在非预期直连"]),("公网 IPv6",["未验证","已实测阻断","观察到公网 IPv6"])]:
            cb=Choice();cb.setObjectName("manualChoice");cb.setAccessibleName(key);cb.addItems(opts)
            title=item(key,"criterion");title.setBuddy(cb);results.addWidget(title);results.addWidget(cb);self.inputs.append(cb)
        results.addStretch()
        footer=QHBoxLayout();footer.setSpacing(8)
        footer.addWidget(item("仅保留本次判定，重新记录会替换该窗口的样本。" if self.binding else
                              "启动线路并核实出口后可记录。","manualDetail"))
        footer.addStretch()
        save=button("记录本次结果","primary",self.submit);save.setObjectName("reviewSave");save.setEnabled(bool(self.binding))
        footer.addWidget(button("关闭",fn=self.reject));footer.addWidget(save);outer.addLayout(footer)
    def done(self,result):
        for edit in self.inputs[:2]:edit.setText("")
        super().done(result)
    def submit(self):
        if not self.binding or self.binding!=self.parent().sample_binding(self.target):
            self.reject();QMessageBox.warning(self.parent(),"记录未保存","线路或受测窗口已变化，请重新检测。");return
        try:
            self.result_data={k:observed(w.text(),self.parent().actual) for k,w in zip(self.fields[:2],self.inputs[:2])}
            for k,w in zip(self.fields[2:],self.inputs[2:]):
                self.result_data[k]={1:"ok",2:"fail"}.get(w.currentIndex(),"unknown")
        except ValueError as e:QMessageBox.warning(self,"请重新填写",str(e));return
        self.accept()
