from html import escape
from PySide6.QtCore import Qt, QSignalBlocker
from pathlib import Path
from PySide6.QtWidgets import (QCheckBox,QDialog,QFormLayout,QLineEdit,QSpinBox,
    QWidget,QFileDialog,QHBoxLayout,QInputDialog)
from .model import (ROUTE_LABELS, make_account, clean_label, fingerprint, verge_profiles,
                    parse_residential_line, node_alias, node_label, validate_fixed_route)
from .theme import Choice, button, icon, label
from .dialog_shell import DialogShell, form_section
from .targets import TARGETS, WEB_BROWSERS


def safe_alias(value,default="节点"):
    s=str(value)
    return default if not s or "://" in s or "@" in s or any(ord(c)<32 for c in s) else s[:70]


class Form(QDialog):
    def __init__(self,parent,title,glyph):
        super().__init__(parent)
        self.shell=DialogShell(self,title,glyph)
        self.form=QFormLayout()
        self.form.setHorizontalSpacing(20);self.form.setVerticalSpacing(10)
        self.form.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.shell.fields.addLayout(self.form)
        self.error=self.shell.error
    def actions(self,text):
        self.shell.actions(self,text)
    def fail(self,e):
        self.error.setText(str(e));self.error.show()


class DownloadForm(Form):
    def add_download_option(self):
        self.direct=QCheckBox("仅本次直接下载（跳过本机代理）")
        self.direct.setObjectName("directDownload")
        self.hint=label("默认使用本机 HTTP 代理，失败时不会自动直连。\n"
                        "直连时，系统会解析订阅域名，订阅服务商可见本机出口 IP。","sub")
        self.hint.setObjectName("dialogHint")
        self.hint.setWordWrap(True)
        self.direct.setAccessibleDescription(self.hint.text())
        self.form.addRow("下载",self.direct)
        self.form.addRow(self.hint)


class RefreshForm(DownloadForm):
    def __init__(self,parent,name):
        super().__init__(parent,"刷新订阅","refresh")
        self.shell.add_owner(safe_alias(name,"远程订阅"))
        self.add_download_option()
        self.actions("刷新")
    def submit(self):
        self.accept()


class SubForm(DownloadForm):
    def __init__(self,parent):
        super().__init__(parent,"导入订阅","layers")
        self.source=Choice();self.source.addItems(["Clash Verge 已有订阅","订阅链接","本地 YAML"])
        self.name=QLineEdit();self.name.setMaxLength(80);self.name.setPlaceholderText("例如：日常线路")
        self.url=QLineEdit();self.url.setEchoMode(QLineEdit.PasswordEchoOnEdit);self.url.setPlaceholderText("https://…")
        self.verge=Choice()
        try: entries=verge_profiles()
        except Exception: entries=[]
        for n,p in entries:self.verge.addItem(n,p)
        self.file=QLineEdit();self.file.setReadOnly(True)
        self.filebox=QWidget();r=QHBoxLayout(self.filebox);r.setContentsMargins(0,0,0,0);r.addWidget(self.file);r.addWidget(button("选择文件",fn=self.pick))
        self.form.addRow("来源",self.source);self.form.addRow("本机订阅",self.verge);self.form.addRow("链接",self.url);self.form.addRow("文件",self.filebox);self.form.addRow("名称",self.name)
        self.add_download_option()
        self.source.currentIndexChanged.connect(self.changed)
        self.verge.currentIndexChanged.connect(self.suggest)
        if not entries:self.source.setCurrentIndex(1)
        self.changed();self.actions("导入")
    def suggest(self):
        if self.source.currentIndex()==0:self.name.setText(safe_alias(self.verge.currentText(),"本机订阅"))
    def changed(self,*_):
        i=self.source.currentIndex()
        for j,w in enumerate([self.verge,self.url,self.filebox]):self.form.setRowVisible(w,i==j)
        for w in (self.direct,self.hint):self.form.setRowVisible(w,i==1)
        self.direct.setChecked(False)
        self.suggest()
        self.shell.scroll.updateGeometry()
        if self.isVisible():self.adjustSize()
    def pick(self):
        p,_=QFileDialog.getOpenFileName(self,"选择 Clash YAML","","Clash YAML (*.yaml *.yml);;所有文件 (*)")
        if p:self.file.setText(p);self.name.setText(Path(p).stem)
    def submit(self):
        try:
            name=clean_label(self.name.text()); i=self.source.currentIndex()
            value=[self.verge.currentData(),self.url.text().strip(),self.file.text()][i]
            if not value:raise ValueError("请选择来源或填写链接。")
            self.result_data=(name,"url" if i==1 else "file",value)
            self.accept()
        except ValueError as e:self.fail(e)


class AccountForm(Form):
    def __init__(self,parent,state,existing=None):
        super().__init__(parent,"配置账号 IP" if existing else "添加账号","user")
        self.existing=existing;self.subs=state["subscriptions"];self.private=state.get("privacy",True)
        self.name=QLineEdit();self.name.setPlaceholderText("例如：工作账号")
        self.target=Choice();self.target.setObjectName("defaultApp")
        for key,t in TARGETS.items():self.target.addItem(t.title,key)
        self.target.setCurrentIndex(self.target.findData((existing or {}).get("target",state.get("target","desktop"))))
        self.route=Choice();self.route.setObjectName("routeMode")
        for key,title in ROUTE_LABELS.items():
            self.route.addItem(title,key)
        initial=existing.get("route","chain") if existing else ("chain" if self.subs else "residential")
        self.route.setCurrentIndex(self.route.findData(initial))
        self._previous_route=None
        self._home_ip=""
        self.sub=Choice()
        for s in self.subs:self.sub.addItem(s["name"],s["id"])
        self.front=Choice();self.front.setMinimumWidth(230)
        self.front.setPlaceholderText("原节点已变更，请重新选择")
        self.front_eye=button("前置节点","quiet",self.toggle_node_names)
        self.front_eye.setObjectName("toggleNodeNames")
        self.front_eye.setLayoutDirection(Qt.RightToLeft)
        self.front_eye.setStyleSheet("QPushButton {padding:0;font-size:14px;font-weight:400;color:#39455e;}")
        self.kind=Choice();self.kind.addItems(["HTTPS","HTTP","SOCKS5"])
        self.server=QLineEdit();self.server.setPlaceholderText("服务器域名或 IP");self.server.setEchoMode(QLineEdit.PasswordEchoOnEdit)
        self.port=QSpinBox();self.port.setButtonSymbols(QSpinBox.NoButtons);self.port.setFixedWidth(83);self.port.setRange(1,65535);self.port.setValue(443)
        self.user=QLineEdit();self.user.setEchoMode(QLineEdit.PasswordEchoOnEdit);self.secret=QLineEdit();self.secret.setEchoMode(QLineEdit.Password)
        self.ip=QLineEdit();self.ip.setPlaceholderText("服务商提供的固定出口 IPv4");self.ip.setEchoMode(QLineEdit.PasswordEchoOnEdit)
        self.kind.currentTextChanged.connect(lambda s:self.port.setValue({"HTTPS":443,"HTTP":8080,"SOCKS5":1080}[s]))
        addr=QWidget();r=QHBoxLayout(addr);r.setContentsMargins(0,0,0,0);r.addWidget(self.server,1);r.addWidget(self.port)
        protocol=QWidget();pr=QHBoxLayout(protocol);pr.setContentsMargins(0,0,0,0);pr.addWidget(self.kind,1);pr.addWidget(button("粘贴家宽资料","secondary",self.paste_record,"copy"))
        self._home_rows=(protocol,addr,self.user,self.secret)
        self.form.addRow("账号名称",self.name);self.form.addRow("默认应用",self.target)
        self.form.addRow(form_section("网络线路"))
        for k,w in [("线路模式",self.route),
                    ("Clash 订阅",self.sub),(self.front_eye,self.front),("家宽协议",protocol),("家宽入口",addr),
                    ("代理用户名",self.user),("代理密码",self.secret),("预期出口 IP",self.ip)]:
            self.form.addRow(k,w)
        binding=existing or (state.get("pending_front") if not state.get("accounts") else None)
        if binding and initial!="residential":
            self.sub.setCurrentIndex(self.sub.findData(binding["sub"]))
        self.nodes(binding=binding if initial!="residential" else None)
        self._previous_fp=self.front.currentData()
        if existing:
            self.name.setText(existing["name"])
            n=existing.get("residential")
            if n and initial!="subscription":
                self.kind.setCurrentText("SOCKS5" if n["type"]=="socks5" else ("HTTPS" if n.get("tls") else "HTTP"))
                self.server.setText(n["server"]);self.port.setValue(n["port"])
                self.user.setText(n.get("username",""));self.secret.setText(n.get("password",""))
            self.ip.setText(existing.get("expected",""))
        self.actions("保存账号")
        self.route.currentIndexChanged.connect(self.route_changed)
        self.sub.currentIndexChanged.connect(self.nodes)
        self.front.currentIndexChanged.connect(self.node_changed)
        self.route_changed()

    def route_changed(self,*_):
        mode=self.route.currentData()
        needs_sub=mode!="residential"
        previous=self._previous_route
        if previous is not None and previous!=mode:
            # A subscription exit and a residential endpoint may have unrelated
            # IPs. Keep the residential draft private to this dialog.
            if mode=="subscription":
                self._home_ip=self.ip.text()
                self.ip.clear()
            elif previous=="subscription":
                self.ip.setText(self._home_ip)
            self.front.setCurrentIndex(0)
        self._previous_route=mode
        self.error.hide()
        for widget in (self.sub,self.front):
            self.form.setRowVisible(widget,needs_sub and bool(self.subs))
        for widget in self._home_rows:
            self.form.setRowVisible(widget,mode!="subscription")
        self.front_eye.setText("出口节点" if mode=="subscription" else "前置节点")
        self.front.setAccessibleName(self.front_eye.text())
        self.ip.setPlaceholderText("可留空，本次连接自动锁定出口" if mode=="subscription" else "服务商提供的固定出口 IPv4")
        if needs_sub and not self.subs:
            self.fail("请先到「Clash 配置」导入订阅，或选择「家宽免前置」。")
        self.shell.scroll.updateGeometry()
        self.adjustSize()

    def node_changed(self,*_):
        fp=self.front.currentData()
        if self.route.currentData()=="subscription" and fp!=self._previous_fp:
            self.ip.clear()
        self._previous_fp=fp

    def paste_record(self):
        raw,ok=QInputDialog.getText(self,"粘贴家宽资料","地址:端口:用户名:密码（沿用所选协议），或带协议的代理地址",QLineEdit.Password)
        if not ok:return
        try:
            typ,host,port,usr,pwd=parse_residential_line(raw,self.kind.currentText())
            self.kind.setCurrentText(typ);self.server.setText(host);self.port.setValue(port);self.user.setText(usr);self.secret.setText(pwd);self.error.hide()
        except ValueError as e:self.fail(e)
    def nodes(self,*_,binding=None):
        binding=binding or {}
        fixed=binding.get("front","")
        alias=binding.get("front_alias","")
        self.front.clear();self.front.addItem("自动 · 优先上次可用节点","")
        sub=next((s for s in self.subs if s["id"]==self.sub.currentData()),None)
        self._nodes=sub["nodes"] if sub else []
        self._node_names=[""]
        indices={}
        selected=-1
        for node in self._nodes:
            fp,name=fingerprint(node),node["name"]
            if self.private and fp in indices:
                i=indices[fp]
            else:
                i=self.front.count()
                indices[fp]=i
                text=f"节点 {i:02d}"
                if not self.private:
                    text=node_label(name,text)
                self.front.addItem(text,fp)
                self._node_names.append(name)
                if not self.private:
                    self.front.setItemData(i,"<qt>"+escape(text)+"</qt>",Qt.ToolTipRole)
            if fp==fixed and name==alias:
                selected=i
                self._node_names[i]=name
        self.front.setCurrentIndex(selected if selected>=0 else self.front.findData(fixed))
        self.update_node_eye()
    def update_node_eye(self):
        action="显示节点名称" if self.private else "隐藏节点名称"
        self.front_eye.setAccessibleName(action)
        self.front_eye.setToolTip(action+"（仅本次弹窗）")
        self.front_eye.setIcon(icon("eye" if self.private else "eyeOff","#576887",17))
        self.front_eye.setEnabled(bool(self._nodes))
    def toggle_node_names(self):
        index=self.front.currentIndex()
        binding={"front":self.front.currentData(),"front_alias":self._node_names[index] if index>=0 else ""}
        self.private=not self.private
        # Expanding aliases must not trigger the "different exit" IP reset.
        with QSignalBlocker(self.front):
            self.nodes(binding=binding)
    def submit(self):
        try:
            mode=self.route.currentData()
            needs_sub=mode!="residential"
            if needs_sub and not self.sub.currentData():
                raise ValueError("请先到「Clash 配置」导入订阅，或选择「家宽免前置」。")
            if needs_sub and (self.front.count()<2 or self.front.currentIndex()<0):
                raise ValueError("请选择可用的订阅节点，或切换到其他订阅。")
            sub=self.sub.currentData() if needs_sub else ""
            fixed=self.front.currentData() if needs_sub else ""
            home=(self.kind.currentText(),self.server.text(),self.port.value(),self.user.text(),self.secret.text()) \
                if mode!="subscription" else ("","",0,"","")
            result=make_account(self.name.text(),sub,*home,self.ip.text(),fixed,
                                self.existing,route=mode)
            if fixed:
                validate_fixed_route(result, next(n for n in self._nodes if fingerprint(n)==fixed))
            self.result_data=result
            if fixed and (alias:=node_alias(self._nodes,fixed,self._node_names[self.front.currentIndex()])):
                self.result_data["front_alias"]=alias
            if self.existing and (mode!=self.existing.get("route","chain") or
                                  fixed!=self.existing.get("front","") or sub!=self.existing.get("sub","")):
                self.result_data["last"]=""
            self.result_data["target"]=self.target.currentData()
            if self.target.currentData() in WEB_BROWSERS:
                self.result_data["web_browser"]=WEB_BROWSERS[self.target.currentData()]
            self.accept()
        except ValueError as e:self.fail(e)
