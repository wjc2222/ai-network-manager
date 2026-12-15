"""Keep queued Qt results, route ownership and transient views within one account."""
import time
from PySide6.QtCore import QEvent, QTimer, QSize
from PySide6.QtWidgets import QDialog, QLabel, QPushButton, QVBoxLayout

from . import desktop
from .targets import TARGETS
from .model import account_dir, by_id, profile_root, valid_exit_check
from .route_trends import sanitize_samples
from .theme import button, divider, icon, icon_label, label, row


class AccountScope:
    def init_scope(self):
        self.rechecking = False
        self.exit_generation = None
        self.pending_exit_records = set()
        self.unsaved_exit_records = set()
        self.pending_account = None
        self.route_token = self.task_token = None
        self.last_sample_token, self.last_sample_seq = None, 0
        self.unclosed_test = None
        self.reveal = None
        self.reveal_timer = QTimer(self)
        self.reveal_timer.setSingleShot(True)
        self.reveal_timer.timeout.connect(self.mask_home)

    def can_probe_exit(self, owner):
        if (owner != self.state["selected"] or not self.selected() or self.busy
                or self.closing or self.pending_account or self.rechecking or self.unclosed_test):
            return False
        if self.mode == "up":
            return self.session.active and self.account_id == owner
        return (self.mode in ("idle", "failed") and not self.session.active
                and self.route_token is None)

    def probe_account_exit(self, owner):
        if self.can_probe_exit(owner):
            self.start("check" if self.mode == "up" else "probe_once")

    def record_exit(self, result, *, node="", defer=False, latency_ms=None):
        account = self.selected()
        if (not account or self.account_id != account["id"] or self.pending_account
                or self.mode in ("stopping", "stop_failed")):
            return
        record = {"at": int(time.time()), "result": result}
        if not valid_exit_check(record):
            return
        # Keep only the outcome and timestamp. The node preference already exists.
        account["exit_check"] = record
        if result != "interrupted":
            self._append_sample(account, record, latency_ms)
        if node:
            account["last"] = node
        self.pending_exit_records.add(self.account_id)
        if not defer:
            self.flush_exit_records()

    def _append_sample(self, account, record, latency_ms):
        history = sanitize_samples(account.get("route_samples"))
        history.append(dict(record, latency_ms=latency_ms))
        account["route_samples"] = sanitize_samples(history)

    def record_loss(self):
        account = self.selected()
        if (self.mode != "up" or not account or self.pending_account
                or self.account_id != account["id"]):
            return
        # A dropped session is a stability event, not a new exit verification.
        self._append_sample(account, {"at": int(time.time()), "result": "lost"}, None)
        self.pending_exit_records.add(self.account_id)
        self.flush_exit_records()

    def flush_exit_records(self):
        if not self.pending_exit_records:
            return
        try:
            self.store.save(self.state)
        except (ValueError, OSError):
            if not self.pending_exit_records <= self.unsaved_exit_records:
                self.log("核验记录仅在本次运行中可见，请检查本地存储。")
            self.unsaved_exit_records.update(self.pending_exit_records)
        else:
            self.pending_exit_records.clear()
            self.unsaved_exit_records.clear()

    def preference(self, key, default):
        return (self.selected() or {}).get(key, self.state.get(key, default))

    def set_preference(self, key, value):
        owner = self.state["selected"]
        def update(state):
            target = by_id(state["accounts"], owner) if owner else state
            target[key] = value
        return self.save(update)

    def show_ip(self):
        if getattr(self, "discreet", False):
            return False
        return self.reveal if self.reveal is not None else not self.state.get("privacy", True)

    def home_ip(self, value):
        return value if self.show_ip() else "•••  •••  •••  •••"

    def measured_home_exit(self):
        account = self.selected()
        if not account or self.account_id != account["id"] or self.pending_account:
            return ""
        if self.mode == "up":
            return self.actual
        return self.mismatch if self.mode == "failed" else ""

    def ip_button(self):
        eye = button("", "quiet")
        eye.setObjectName("toggleHomeIP")
        eye.setIconSize(QSize(18,18))
        eye.setFixedSize(30,28)
        self._update_ip_button(eye)
        eye.clicked.connect(lambda: self.toggle_ip(eye))
        return eye

    def _update_ip_button(self, eye):
        shown = self.show_ip()
        name = "隐藏出口 IP" if shown else "显示出口 IP"
        eye.setAccessibleName(name)
        eye.setToolTip(name)
        eye.setIcon(icon("eyeOff" if shown else "eye", "#737670", 18))

    def _ip_widgets(self):
        page = self.scroll.widget() if self.navindex == 0 else None
        if page is None:
            return None, None
        return page.findChild(QLabel, "homeExitIP"), page.findChild(QPushButton, "toggleHomeIP")

    def toggle_ip(self, button):
        field, current = self._ip_widgets()
        value = self.measured_home_exit()
        if getattr(self, "discreet", False) or field is None or current is not button or not value:
            return
        self.reveal = not self.show_ip()
        if self.reveal:
            self.reveal_timer.start(30000)
        else:
            self.reveal_timer.stop()
        field.setText(self.home_ip(value))
        self._update_ip_button(button)

    def mask_home(self):
        if getattr(self, "reveal", None) is True:
            self.reveal_timer.stop()
            self.reveal = False
            field, eye = self._ip_widgets()
            if field is not None and eye is not None:
                field.setText(self.home_ip(""))
                self._update_ip_button(eye)

    def hideEvent(self, event):
        self.mask_home()
        super().hideEvent(event)

    def changeEvent(self, event):
        if event.type() == QEvent.WindowStateChange and self.isMinimized():
            self.mask_home()
        super().changeEvent(event)

    def profile_check(self, account):
        try:
            return desktop.profile_status(account_dir(account), profile_root())
        except (ValueError, OSError, desktop.DesktopError):
            return {target.leaf:"异常" for target in TARGETS.values()}

    def usable_profile(self, account):
        statuses = self.profile_check(account)
        if any(statuses.get(t.leaf) not in ("未创建","已绑定","旧版待核验") for t in TARGETS.values()):
            self.warn("账号资料归属异常，已拒绝切换或启动。原文件已保留。")
            return False
        return True

    def isolation_details(self, account):
        statuses = self.profile_check(account)
        dlg = QDialog(self)
        dlg.setWindowTitle("隔离详情")
        dlg.setMinimumWidth(468)
        v = QVBoxLayout(dlg)
        v.setContentsMargins(24,22,24,22)
        v.setSpacing(15)
        v.addLayout(row(icon_label("lock"),label("账号资料","section"),None,
                        label(account["id"][:10],"muted")))
        v.addWidget(divider())
        for target in TARGETS.values():
            status = statuses[target.leaf]
            v.addLayout(row(label(target.title),None,label(status,"flag" if status=="已绑定" else "sub")))
        v.addLayout(row(label("线路与拦截规则"),None,label("按账号保存","sub")))
        v.addLayout(row(label("测速、连接与运行记录"),None,label("切换后清空","sub")))
        v.addWidget(divider())
        note=label("首次打开时创建专属目录。切换会保留各自的登录资料。整个管理器由同一 Windows 用户使用。","sub")
        note.setWordWrap(True)
        v.addWidget(note)
        v.addLayout(row(None,button("完成","primary",dlg.accept)))
        dlg.exec();dlg.deleteLater()

    def reset_account_scope(self):
        self.clear_evidence()
        self.account_id = ""
        self.logs = []
        self.confirmed = set()
        self.filter_text = ""
        self.conn_kind = "全部"
        self.active_rules = []
        self.attempt = ""
        self._proxy_view_scope = None
        self._proxy_view = {}
        self._proxy_times = {}
        self._proxy_job = None
        self.reveal_timer.stop()
        self.reveal = None
        self.route_token = self.task_token = None
        self.testing_env = self.speed_busy = self.busy = False

    def receive_route(self, event, envelope):
        token, owner, data = envelope
        if token is None or token is not self.route_token or owner != self.state["selected"]:
            return
        if event in ("ended", "stop_failed"):
            if event == "ended":
                self.route_token = None
        elif self.mode in ("stopping", "stop_failed"):
            return
        seq = data.get("sample_seq")
        if seq is not None:
            if type(seq) is not int or (token is self.last_sample_token and seq <= self.last_sample_seq):
                return
            self.last_sample_token, self.last_sample_seq = token, seq
        self.on_event(event, data)

    def switch(self, new):
        target = by_id(self.state["accounts"], new)
        if not target or new == self.state["selected"]:
            return
        if self.pending_account or self.mode in ("stopping","stop_failed") or self.closing:
            self.draw()
            return
        if not self.usable_profile(target):
            self.draw()
            return
        if self.busy and not (self.testing_env or self.speed_busy or self.proxy_testing):
            self.warn("有操作尚未完成，请稍后切换。")
            self.draw()
            return
        original = (self.state["selected"], self.route_token, self.exit_generation, self.session)
        if self.session.active and not self.ask("切换会关闭当前账号的受管窗口并停止线路。请先保存工作。"):
            self.draw()
            return
        if (self.mode in ("stopping", "stop_failed") or self.closing or self.pending_account
                or original != (self.state["selected"], self.route_token, self.exit_generation, self.session)):
            self.draw()
            return
        if not self.ensure_inline_stopped():
            return
        self.pending_account = new
        self.reveal_timer.stop()
        self.reveal = False
        self.speed_cancel.set()
        self.cancel_proxy_test()
        self.mode = "stopping"
        if self.session.active:
            self.session.stop()
        self.finish_switch()

    def finish_switch(self):
        # The worker can exit before its final queued event reaches the UI.
        # Both worker teardown and the matching acknowledgement are required.
        if not self.pending_account or self.closing:
            return
        if self.route_token is not None or self.busy or self.proxy_testing or self.unclosed_test:
            self.draw()
            return
        if self.session.active:
            QTimer.singleShot(50, self.finish_switch)
            return
        new, self.pending_account = self.pending_account, None
        target = by_id(self.state["accounts"], new)
        self.clear_evidence()
        if not self.ensure_inline_stopped():
            return
        if target and self.usable_profile(target) and self.save(lambda state: state.update(selected=new)):
            self.reset_account_scope()
            self.goto(0)
        else:
            self.draw()

    def stop_failure(self, message):
        self.rechecking = False
        self.exit_generation = None
        self.clear_review()
        self.pending_account = None
        self.force_exit = self.closing = False
        self.mode = "stop_failed"
        self.reset_metrics()
        self.reveal = False
        self.port = 0
        self.actual = self.front = ""
        self.probe_names = []
        self.last_error = message
        self.log(message)
        self.goto(0)
