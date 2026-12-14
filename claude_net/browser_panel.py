"""Explicit consent for sharing one verified route with an existing browser profile."""
import os
from pathlib import Path
import sys

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QDialog, QVBoxLayout, QApplication
from .bridge import BrowserBridge
from .theme import label, button, row, divider, icon_label


def extension_folder():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent/"浏览器扩展"
    return Path(__file__).resolve().parent.parent/"browser_extension"


class BrowserPanel:
    def sharing(self):
        return self.bridge is not None and self.bridge.core is not None and self.mode=="up"

    def authorize_browser(self):
        if self.sharing():
            self.bridge.revoke()
            self.log("已断开日常浏览器的转发。")
        elif self.mode=="up" and self.port and not self.pending_account and self.account_id==self.state["selected"]:
            try:
                if self.bridge is None:self.bridge=BrowserBridge()
                self.session.share_browser(self.bridge,self.port)
            except OSError:
                self.warn("无法独占本机端口 18765，未接入日常浏览器。")
                return
            except ValueError as e:
                self.warn(str(e));return
            self.log("已允许日常浏览器使用本次线路，扩展状态请在浏览器中确认。")
        self.draw()

    def browser_dialog(self,*_):
        dlg=QDialog(self);dlg.setWindowTitle("日常浏览器");dlg.setFixedWidth(542)
        v=QVBoxLayout(dlg);v.setContentsMargins(24,22,24,20);v.setSpacing(13)
        def line(s):
            w=label(s,"sub");w.setWordWrap(True);v.addWidget(w)
        v.addLayout(row(icon_label("globe","#328269",22),label("Chrome 与 Edge","section"),None))
        line("仅转发 Claude、Gemini 和指定服务域名。日常浏览器沿用原有登录，切换线路不会切换网页账号。")
        v.addWidget(divider())
        v.addWidget(label("1   加载两个扩展","value"))
        line("在扩展页开启开发者模式，分别加载「断线保护扩展」和「浏览器扩展」。每个浏览器配置都需加载。")
        folder=extension_folder()
        guard=folder.parent/("断线保护扩展" if getattr(sys,"frozen",False) else "guard_extension")
        def explore(path):
            try:os.startfile(str(path))
            except OSError:self.warn("未找到扩展目录，请完整解压新版软件。")
        def copy_path():
            QApplication.clipboard().setText(str(folder.parent))
            copy.setText("已复制")
        copy=button("复制父目录",fn=copy_path,ic="copy")
        v.addLayout(row(button("断线保护扩展",fn=lambda:explore(guard),ic="folder"),
                        button("浏览器扩展",fn=lambda:explore(folder),ic="folder"),copy,None))
        address=label("chrome://extensions/      edge://extensions/","sub")
        address.setTextInteractionFlags(Qt.TextSelectableByMouse);v.addWidget(address)
        v.addWidget(divider());v.addWidget(label("2   授权当前线路","value"))
        note=label("","sub");note.setWordWrap(True);v.addWidget(note)
        control=button("允许本次转发","primary",self.authorize_browser)
        v.addLayout(row(control,None))
        v.addWidget(divider());v.addWidget(label("3   在扩展中启用代理规则","value"))
        line("确认「断线保护」显示「已就绪」，保存输入后重载相关标签。重启后先核对状态。停线会断开转发，停用扩展规则会恢复原路线。")
        v.addLayout(row(None,button("完成",fn=dlg.accept)))
        def refresh():
            active=self.sharing()
            control.setText("断开本次转发" if active else "允许本次转发")
            control.setEnabled(self.mode=="up" and not self.pending_account and not self.closing)
            if active:
                with self.bridge.lock:seen=self.bridge.seen.copy()
                names=[title for k,title in (("claude","Claude"),("gemini","Gemini")) if seen[k]]
                msg="已收到连接请求  ·  "+"、".join(names) if names else "已授权，等待浏览器连接。"
            else:msg="仅在本次线路有效，切换账号后需重新授权。" if self.mode=="up" else "请先返回保护页，点击「检查出口 IP」。"
            note.setText(msg)
        timer=QTimer(dlg);timer.timeout.connect(refresh);timer.start(500)
        refresh();dlg.exec();timer.stop();dlg.deleteLater()
