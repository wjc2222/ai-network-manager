"""Session-only checks. Never inspect browser storage or provider identities."""
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QDialog, QLabel, QPushButton, QVBoxLayout

from .targets import TARGETS
from .theme import button, card, divider, icon_label, label, row


def login_source(key):
    if key == "desktop":
        return "Claude Desktop", "邮件登录链接可能打开日常浏览器，请核对登录邮箱和回到的窗口。"
    if key == "antigravity":
        return "Google 账号授权", "浏览器授权时，请核对 Google 账号和返回的 Antigravity 窗口。"
    domain = {"OpenAI": "chatgpt.com", "Claude": "claude.ai",
              "Google": "gemini.google.com"}[TARGETS[key].service]
    return domain, "请在个人菜单核对登录账号，授权时再确认所选账号。"


class LoginReview:
    def init_review(self):
        self.confirmed = set()
        self.clear_review()
        self.observation_timer = QTimer(self)
        self.observation_timer.timeout.connect(self.refresh_observation)
        self.observation_timer.start(2000)

    def clear_review(self):
        self.window_instances = {}
        self.reviewed_logins = {}
        self.sockets = "未采样"
        self.socket_stamp = None

    def window_changed(self, key, *, opened, instance=None):
        self.invalidate_sample(key)
        self.reviewed_logins.pop(key, None)
        self.sockets = "未采样"
        self.socket_stamp = None
        if opened:
            self.window_instances[key] = instance if instance is not None else object()
        else:
            self.window_instances.pop(key, None)

    def socket_status(self):
        if not self.app_open or self.mode != "up" or self.sockets == "未采样":
            return "未采样"
        if self.socket_stamp is None or not 0 <= time.monotonic() - self.socket_stamp <= 15:
            return "采样已过期"
        return self.sockets

    def refresh_observation(self):
        if self.expire_samples() and self.navindex == 2 and not self.inline_host and not self.closing:
            self.draw()
        if self.reviewed_logins:
            for key in list(self.reviewed_logins):
                self.identity_reviewed(key)
            if self.navindex == 0 and self.scroll.widget():
                review = self.scroll.widget().findChild(QPushButton, "loginReview")
                if review and self.preference("target", "desktop") not in self.reviewed_logins:
                    review.setText("登录核对")
        if self.navindex == 2 and self.scroll.widget():
            for field in self.scroll.widget().findChildren(QLabel, "socketHealth"):
                field.setText(self.socket_status())

    def login_scope(self, key):
        scope = self.route_scope()
        instance = self.window_instances.get(key)
        if scope and instance is not None and key in self.app_open:
            visible = self.session.window_snapshot(self.exit_generation, self.port, key, instance)
            if visible:
                return scope, instance, visible
        return None

    def identity_reviewed(self, key):
        if key not in self.reviewed_logins:
            return False
        if self.reviewed_logins[key] != self.login_scope(key):
            self.reviewed_logins.pop(key, None)
            return False
        return True

    def login_review(self):
        account = self.selected()
        if not account or self.pending_account or self.closing:
            return
        key = self.preference("target", "desktop")
        spec = TARGETS[key]
        owner = account["id"]
        binding = self.profile_check(account).get(spec.leaf, "异常")
        scope = self.login_scope(key)
        reviewed = bool(scope) and self.reviewed_logins.get(key) == scope and binding == "已绑定"
        if not reviewed:
            self.reviewed_logins.pop(key, None)
        source, guidance = login_source(key)
        dlg = QDialog(self)
        dlg.setWindowTitle("登录与隔离")
        dlg.setFixedWidth(492)
        box = QVBoxLayout(dlg)
        box.setContentsMargins(24, 22, 24, 22)
        box.setSpacing(16)
        box.addLayout(row(icon_label("lock", "#4b60bb", 21), label("登录核对", "section"), None))
        facts, lines = card()
        for title, value in (("管理器账号", self.display_owner(account["id"], account["name"]) if getattr(self, "discreet", False) else account["name"]), ("受管窗口", spec.title),
                             ("登录入口", source), ("独立资料目录", binding)):
            field = label(value)
            field.setFixedWidth(284)
            field.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            field.setWordWrap(title == "管理器账号")
            lines.addLayout(row(label(title, "sub"), None, field))
        lines.addWidget(divider())
        status = label("本人已核对" if reviewed else ("等待本人核对" if scope else "请先打开受管窗口"))
        if binding not in ("已绑定", "未创建"):
            status.setText("请先检查资料归属")
        lines.addLayout(row(label("本次身份", "sub"), None, status))
        box.addWidget(facts)
        for text in (guidance, "日常浏览器和外部回调不受管理器保护。管理器不读取登录密码或网站身份。核对仅对本次窗口有效，网页内换号后请重新核对。"):
            paragraph = label(text, "sub")
            paragraph.setWordWrap(True)
            box.addWidget(paragraph)

        def still_current():
            return (scope is not None and owner == self.state["selected"]
                    and self.preference("target", "desktop") == key and self.login_scope(key) == scope)

        def finish():
            if (still_current() and binding == "已绑定"
                    and self.profile_check(self.selected()).get(spec.leaf) == "已绑定"):
                if reviewed:
                    self.reviewed_logins.pop(key, None)
                else:
                    self.reviewed_logins[key] = scope
                dlg.accept()
            else:
                expire()

        def expire():
            if self.reviewed_logins.get(key) == scope:
                self.reviewed_logins.pop(key, None)
            confirm.setEnabled(False)
            status.setText("状态已变化，请重新打开")
            timer.stop()

        confirm = button("撤销核对" if reviewed else "我已核对身份", "primary", finish)
        confirm.setObjectName("confirmIdentity")
        confirm.setEnabled(bool(scope) and binding == "已绑定")
        confirm.setAutoDefault(False)
        done = button("完成", fn=dlg.reject)
        done.setDefault(True)
        box.addLayout(row(None, done, confirm))
        timer = QTimer(dlg)
        timer.timeout.connect(lambda: None if still_current() else expire())
        if scope:
            timer.start(500)
        accepted = dlg.exec() == QDialog.Accepted
        timer.stop()
        dlg.deleteLater()
        if accepted or not self.identity_reviewed(key):
            self.draw()
