"""Account-scoped exit check summaries and actions."""
from datetime import datetime

from PySide6.QtWidgets import QDialog, QHBoxLayout

from .dialog_shell import DialogShell
from .model import ROUTE_LABELS, by_id
from .theme import button, divider, icon_label, label, row


_RESULT = {
    "passed": ("核验通过", "两个探测点返回的出口一致。", "#22735d", "#e6f6ef"),
    "mismatch": ("出口不一致", "实测出口与指定或本次锁定的 IP 不符，线路已拒绝。", "#a34236", "#fdece8"),
    "failed": ("核验失败", "可用线路均未通过双点核验，请检查代理配置。", "#9e5724", "#fff1df"),
    "interrupted": ("核验未完成", "请检查线路配置和本机组件后重试。", "#9e5724", "#fff1df"),
    None: ("暂无记录", "首次核验后显示结果和本地时间。", "#51648c", "#eef2fb"),
}


def card_summary(account, mode, checking):
    if checking:
        return "正在复测", "#475fa6"
    if mode == "up":
        return "出口已验证", "#22735d"
    if mode in ("testing", "lost", "stopping", "stop_failed"):
        return {"testing": "正在验证出口", "lost": "线路已中断", "stopping": "正在停止线路",
                "stop_failed": "停止待确认"}[mode], "#5b6a89"
    record = account.get("exit_check")
    if not record:
        return "出口待验证", "#63718a"
    result = record["result"]
    checked = datetime.fromtimestamp(record["at"])
    stamp = checked.strftime("%H:%M" if checked.date() == datetime.now().date() else "%m-%d %H:%M")
    status = {"passed": "上次通过", "mismatch": "上次出口不符",
              "failed": "上次失败", "interrupted": "上次未完成"}[result]
    return f"{status}  {stamp}", "#52688e" if result == "passed" else _RESULT[result][2]


def configure_probe_button(control, manager, owner):
    live = manager.account_id == owner and manager.mode == "up"
    if manager.account_id == owner and (manager.mode == "testing" or manager.rechecking):
        control.setText("核验中…")
    else:
        control.setText("复测出口" if live else "核验出口")
    control.setEnabled(manager.can_probe_exit(owner))
    control.setToolTip("通过正在使用的线路复测出口" if live else "双点核验后自动关闭临时线路")


class ExitDetails(QDialog):
    def __init__(self, manager, account):
        super().__init__(manager)
        self.manager = manager
        self.owner = account["id"]
        self.shell = DialogShell(self, "出口核验", "shield", width=460)
        self.shell.add_owner(manager.display_owner(account["id"], account["name"]) if getattr(manager, "discreet", False) else account["name"])
        fields = self.shell.fields
        self.result = label("", "section")
        self.result.setObjectName("exitCheckResult")
        self.time = label("", "sub")
        self.time.setObjectName("exitCheckTime")
        self.description = label("", "sub")
        self.description.setWordWrap(True)
        fields.addLayout(row(self.result, None, self.time))
        fields.addWidget(self.description)
        fields.addWidget(divider())
        self.connection = label()
        fields.addLayout(row(icon_label("route", "#6479a0", 16), label("线路模式", "sub"),
                             None, label(ROUTE_LABELS[account.get("route", "chain")])))
        fields.addLayout(row(icon_label("pulse", "#6479a0", 16), label("当前线路", "sub"),
                             None, self.connection))
        footer = QHBoxLayout()
        self.close_action = button("关闭", fn=self.reject)
        self.close_action.setAutoDefault(False)
        footer.addStretch()
        footer.addWidget(self.close_action)
        self.verify = None
        if self.owner == manager.state["selected"]:
            self.verify = button("", "primary", self.check, "refresh")
            self.verify.setObjectName("dialogCheckExit")
            self.verify.setAutoDefault(False)
            footer.addWidget(self.verify)
        self.shell.outer.addLayout(footer)
        self.refresh()
        manager.events.exit_changed.connect(self.refresh)

    def check(self):
        self.manager.probe_account_exit(self.owner)

    def refresh(self):
        account = by_id(self.manager.state["accounts"], self.owner)
        if not account:
            self.reject()
            return
        current = self.manager.state["selected"] == self.owner
        mode = self.manager.mode if current and self.manager.account_id == self.owner else "idle"
        record = account.get("exit_check", {})
        title, detail, ink, tint = _RESULT[record.get("result")]
        self.result.setText(title)
        self.result.setStyleSheet(f"color:{ink};background:{tint};border-radius:8px;padding:5px 9px;")
        self.time.setText(datetime.fromtimestamp(record["at"]).strftime("%Y-%m-%d %H:%M:%S") if record else "")
        self.description.setText(detail)
        self.connection.setText({
            "idle": "未连接", "up": "复测中" if self.manager.rechecking else "已连接",
            "testing": "核验中", "failed": "连接失败", "lost": "正在重连",
            "stopping": "正在停止", "stop_failed": "停止待确认",
        }[mode])
        if self.owner in self.manager.unsaved_exit_records:
            self.shell.error.setText("本地保存失败，最新结果暂存于本次运行。")
            self.shell.error.show()
        else:
            self.shell.error.hide()
        if self.verify:
            self.verify.setVisible(current)
            configure_probe_button(self.verify, self.manager, self.owner)
