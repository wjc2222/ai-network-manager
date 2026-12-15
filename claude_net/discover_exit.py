"""One-shot exit discovery for an unsaved residential route."""
from threading import Event, Thread

from PySide6.QtCore import QObject, Qt, Signal, Slot
from PySide6.QtWidgets import QDialog, QHBoxLayout

from . import engine
from .dialog_shell import DialogShell
from .theme import button, label


class _Probe(QObject):
    finished = Signal(str, str)

    def __init__(self):
        super().__init__()
        self.cancel = Event()
        self.core = None

    def run(self, route=None, front=None, home=None, blocked=()):
        """With no route, only retry cleanup of the retained instance."""
        ip = message = ""
        try:
            if route and not self.cancel.is_set():
                self.core = engine.Engine._for_discovery(
                    engine.find_core(), front, home, blocked, route=route)
                self.core.start()
                if not self.cancel.is_set():
                    result = self.core.verify()
                    if result.get("ok") is not True or len(set(result["probes"])) < 2:
                        raise ValueError
                    ip = engine._public_ipv4(result["ip"])
        except engine.EngineError as exc:
            message = str(exc)
        except Exception:
            # Native errors may include the endpoint, credentials or raw responses.
            message = "出口检测失败，请检查协议、代理认证和线路。"
        finally:
            if self.core is not None:
                try:
                    self.core.stop()
                except Exception:
                    ip = ""
                    message = "检测内核尚未确认关闭，请重试停止。"
                else:
                    self.core = None
            self.finished.emit(ip, message)


class DiscoverExit(QDialog):
    """Keep the form modal while allowing the GUI to process cancellation and cleanup."""
    def __init__(self, parent, masked):
        super().__init__(parent)
        self.worker = _Probe()
        self.worker.finished.connect(self._finished, Qt.QueuedConnection)
        self.masked = masked
        self.running = False
        self.ip = ""
        shell = self.shell = DialogShell(self, "检测出口", "shield", width=430)
        self.setMinimumHeight(min(256, self.screen().availableGeometry().height() - 62))
        self.status = label("正在通过所选线路向两个站点核对出口 IPv4…")
        self.status.setWordWrap(True)
        shell.fields.addWidget(self.status)
        self.reveal = button("显示本次 IP", "quiet", self._toggle)
        self.reveal.hide()
        self.cancel = button("取消", fn=self.reject)
        self.confirm = button("填入出口 IP", "primary", self.accept)
        self.confirm.hide()
        footer = QHBoxLayout()
        footer.addWidget(self.reveal)
        footer.addStretch()
        footer.addWidget(self.cancel)
        footer.addWidget(self.confirm)
        shell.outer.addLayout(footer)
        self.cancel.setDefault(True)
        for item in (self.reveal, self.cancel, self.confirm):
            item.setAutoDefault(False)

    def start(self, *args):
        self.running = True
        self.open()
        try:
            Thread(target=self.worker.run, args=args, daemon=True).start()
        except RuntimeError:
            self._finished("", "未能启动检测任务，请重试。")

    def done(self, result):
        if self.running:
            self.worker.cancel.set()
            self.status.setText("正在等待本次检测停止…")
            self.cancel.setEnabled(False)
            return
        if self.worker.core is not None:
            self.worker.cancel.set()
            self.status.setText("正在重试停止…")
            self.cancel.setEnabled(False)
            self.start()
            return
        if result == QDialog.Accepted and not self.ip:
            return
        super().done(result)

    @Slot(str, str)
    def _finished(self, ip, message):
        self.running = False
        self.cancel.setEnabled(True)
        if self.worker.core is not None:
            self.status.setText("检测内核尚未确认关闭，请重试停止。")
            self.cancel.setText("重试停止")
        elif self.worker.cancel.is_set():
            self.reject()
        elif not ip:
            self.status.setText(message)
            self.cancel.setText("返回修改")
        else:
            self.ip = ip
            self.reveal.setVisible(self.masked and not self.parentWidget().discreet)
            self.confirm.show()
            self._show_ip()
        self.adjustSize()

    def _toggle(self):
        self.masked = not self.masked
        self._show_ip()

    def _show_ip(self):
        self.reveal.setText("显示本次 IP" if self.masked else "隐藏本次 IP")
        address = "已隐藏" if self.masked else self.ip
        self.status.setText(f"两站测得相同的公网 IPv4（{address}）。\n"
                            "本次结果无法保证长期固定。保存后若出口改变，连接会被拒绝。是否填入？")
