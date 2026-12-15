"""User-entered service dates. Never read a browser profile or infer a billing cycle."""
from datetime import date, datetime, timezone
from PySide6.QtCore import QDateTime, Qt, QTimer
from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QWidget, QVBoxLayout

from .theme import CalendarDateTimeEdit, label, button, row, card, divider, icon_label
from .dialog_shell import DialogShell

PRODUCTS = {"claude":"Claude", "gemini":"Gemini", "gpt":"ChatGPT", "antigravity":"反重力"}
FIELDS = ("reset", "expiry")


def product_for(key):
    if key == "antigravity": return key
    if key in ("gpt_web", "gpt_chrome", "gpt_app"): return "gpt"
    if key in ("gemini_web", "gemini_chrome"): return "gemini"
    if key in ("desktop", "browser", "chrome"): return "claude"
    raise ValueError("未知的应用。")


def validate_times(values):
    if not isinstance(values, dict) or not values.keys() <= PRODUCTS.keys():
        raise ValueError("账号的额度与会员记录无效。")
    for item in values.values():
        if not isinstance(item, dict) or not item.keys() <= set(FIELDS):
            raise ValueError("账号的时间记录无效。")
        for k, v in item.items():
            if type(v) is int and 946684800 <= v <= 4102444799:
                continue
            if k=="expiry" and isinstance(v,str):
                try:
                    day=date.fromisoformat(v)
                    if day.isoformat()==v and 2000<=day.year<=2099:continue
                except ValueError:pass
            raise ValueError("请填写有效的时间。")


def display_time(which, raw, now=None):
    use_local=now is None
    now=now or datetime.now().astimezone()
    if raw is None:return "未记录", ""
    if isinstance(raw,str):
        d=date.fromisoformat(raw)
        delta=(d-now.date()).days
        return raw, "今天到期" if delta==0 else "日期已过 · 待核实" if delta<0 else f"还有 {delta} 天"
    target=datetime.fromtimestamp(raw,timezone.utc).astimezone(None if use_local else now.tzinfo)
    mins=(raw-int(now.timestamp())+59)//60
    if mins<=0:relative="已到重置点 · 待核实" if which=="reset" else "时间已过 · 待核实"
    elif mins<60:relative=f"还有 {mins} 分钟"
    elif mins<1440:relative=f"还有 {mins//60} 小时"+(f" {mins%60} 分钟" if mins%60 else "")
    else:relative=f"还有 {mins//1440} 天"+(f" {mins%1440//60} 小时" if mins%1440//60 else "")
    return target.strftime("%Y-%m-%d %H:%M"),relative


def _account(state, owner):
    return next((account for account in state["accounts"] if account["id"] == owner), None)


def _write_times(account, product, record):
    if account is None:
        raise ValueError("账号已移除。")
    validate_times({product: record})
    if record:
        account.setdefault("service_times", {})[product] = dict(record)
    else:
        account.get("service_times", {}).pop(product, None)


def set_times(state, owner, product, record):
    if state["selected"] != owner:
        raise ValueError("账号已切换，请重新打开。")
    _write_times(_account(state, owner), product, record)


def _switching(window):
    return window.closing or window.pending_account or window.mode in ("stopping", "stop_failed")


def edit_card_times(window, owner, product):
    if _switching(window) or product not in PRODUCTS:
        return False
    selected = window.state["selected"]
    account = _account(window.state, owner)
    if account is None:
        return False
    original = dict(account.get("service_times", {}).get(product, {}))
    dialog = TimesDialog(window, product, original, account_name=window.display_owner(account["id"], account["name"]) if getattr(window, "discreet", False) else account["name"])

    def apply(state):
        if _switching(window) or state["selected"] != selected:
            raise ValueError("当前账号状态已变化，请重新编辑。")
        target = _account(state, owner)
        if target is None:
            raise ValueError("账号已移除。")
        if target.get("service_times", {}).get(product, {}) != original:
            raise ValueError("这项时间记录已更新，请重新打开后核对。")
        _write_times(target, product, dialog.record)

    try:
        if dialog.exec() != QDialog.Accepted or _switching(window):
            return False
        if window.save(apply):
            window.draw()
            return True
        return False
    finally:
        dialog.deleteLater()


class TimesDialog(QDialog):
    def __init__(self,parent,product,record,*,account_name=None):
        super().__init__(parent)
        self.product = product
        self.shell=DialogShell(self,PRODUCTS[product]+" · 额度与会员","clock",width=504)
        v=self.shell.fields
        if account_name is not None:
            self.shell.add_owner(account_name)
        note=label("按本地时间手动记录。未公布的项目可留空。","sub")
        note.setObjectName("dialogHint")
        note.setWordWrap(True);v.addWidget(note)
        self.checks={};self.edits={}
        for key,title in (("reset","用量下次重置"),("expiry","会员有效至")):
            ck=QCheckBox(title);ck.setObjectName("enabled_"+key)
            e=CalendarDateTimeEdit();e.setObjectName("time_"+key);e.setMinimumWidth(192)
            e.setDateTimeRange(QDateTime.fromString("2000-01-01T00:00",Qt.ISODate),QDateTime.fromString("2099-12-31T23:59",Qt.ISODate))
            raw=record.get(key)
            dt=(QDateTime.fromSecsSinceEpoch(raw).toLocalTime() if type(raw) is int else
                QDateTime.fromString(raw+"T12:00:00",Qt.ISODate) if raw else QDateTime.currentDateTime())
            e.setDateTime(dt);e.setDisplayFormat("yyyy-MM-dd HH:mm")
            ck.setChecked(raw is not None);e.setEnabled(ck.isChecked());ck.toggled.connect(e.setEnabled)
            self.edits[key]=e;self.checks[key]=ck;v.addLayout(row(ck,None,e))
        self.date_only=QCheckBox("会员只记录日期");self.date_only.setChecked(type(record.get("expiry")) is not int)
        self.date_only.setEnabled(self.checks["expiry"].isChecked())
        self.checks["expiry"].toggled.connect(self.date_only.setEnabled)
        def precision():
            self.edits["expiry"].setDisplayFormat("yyyy-MM-dd" if self.date_only.isChecked() else "yyyy-MM-dd HH:mm")
        self.date_only.toggled.connect(precision);precision();v.addLayout(row(None,self.date_only))
        self.error=self.shell.error
        self.shell.actions(self,"保存")
    def submit(self):
        record={}
        for k in FIELDS:
            if not self.checks[k].isChecked():continue
            dt=self.edits[k].dateTime()
            record[k]=dt.date().toString("yyyy-MM-dd") if k=="expiry" and self.date_only.isChecked() else dt.toSecsSinceEpoch()//60*60
        try:validate_times({self.product:record})
        except ValueError as exc:self.error.setText(str(exc));self.error.show();return
        self.record=record
        self.accept()


def time_card(window,a,target):
    product=product_for(target);record=a.get("service_times",{}).get(product,{})
    owner=a["id"];w,v=card(8)
    v.setContentsMargins(19, 11, 19, 14)
    def edit():
        if window.state["selected"]!=owner or window.pending_account:return
        dialog=TimesDialog(window,product,record)
        if dialog.exec()==QDialog.Accepted and window.state["selected"]==owner and not window.pending_account:
            if window.save(lambda st:set_times(st,owner,product,dialog.record)):window.draw()
        dialog.deleteLater()
    manage=button("编辑时间","quiet",edit)
    manage.setObjectName("editServiceTimes")
    manage.setEnabled(not window.pending_account and not window.closing)
    heading=label(PRODUCTS[product]+" · 额度与会员","section")
    v.addLayout(row(heading,None,label("手动记录","sub"),manage) if record else row(heading,None,manage))
    fields=[]
    cols=QHBoxLayout()
    cols.setSpacing(16)
    for k,title in (("reset","用量下次重置"),("expiry","会员有效至")):
        value=label("","value");value.setObjectName("value_"+k)
        rel=label("","sub");col=QVBoxLayout();col.setSpacing(3);col.setAlignment(Qt.AlignTop)
        col.addWidget(label(title,"sub"));col.addWidget(value);col.addWidget(rel)
        group=QHBoxLayout()
        group.setSpacing(11)
        reset=k=="reset"
        emblem=icon_label("refresh" if reset else "clock", "#4964d1" if reset else "#167c73", 19)
        emblem.setFixedSize(35,35)
        emblem.setAlignment(Qt.AlignCenter)
        emblem.setStyleSheet("border-radius:11px;background:"+("#eaf0ff" if reset else "#e3f6f1"))
        group.addWidget(emblem)
        group.addLayout(col,1)
        fields.append((k,value,rel));cols.addLayout(group,1)
    def tick():
        for k,value,rel in fields:
            s,r=display_time(k,record.get(k))
            value.setText(s);rel.setText(r);rel.setVisible(bool(r))
            value.setToolTip("手动记录 · 本地时间" if r else "未填写")
    tick();v.addLayout(cols)
    if record:
        timer=QTimer(w);timer.setInterval(15000);timer.timeout.connect(tick);timer.start()
    return w
