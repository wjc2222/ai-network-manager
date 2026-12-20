"""Render the production Qt widgets with isolated, fictional profiles. No network or logins."""
import argparse
from copy import deepcopy
from datetime import date, timedelta, datetime
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer, Qt, QUrl
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QStackedWidget, QWidget
from claude_net.inline_panel import LinkedSite
from claude_net.catalog_rows import import_details, unavailable_dialog
from claude_net.model import fingerprint
from claude_net.window import MainWindow, SetupWizard


class DemoStore:
    def __init__(self, data):
        self.data = deepcopy(data)

    def load(self):
        return deepcopy(self.data)

    def save(self, data):
        self.data = deepcopy(data)


def sample():
    nodes = [dict(name=f"{city} · {i:02}", type="http", server=f"node{i}.example.invalid",
                  port=443, tls=True)
             for i,city in enumerate(("东京","新加坡","香港","首尔","伦敦","洛杉矶","法兰克福","悉尼","多伦多"),1)]
    sub = dict(id="a"*32, name="工作订阅", source="file", value="", nodes=nodes,
               expiry=(date.today()+timedelta(days=19)).isoformat())
    catalog = [dict(name=n["name"],type=n["type"],index=i) for i,n in enumerate(nodes)]
    catalog.insert(4,dict(name="巴黎 · 10",type="vless",unavailable="暂不支持 ECH"))
    subs=[]
    for i, days in enumerate((192, 531, 323, 112)):
        subs.append(dict(sub,id="abcd"[i]*32,expiry=(date.today()+timedelta(days=days)).isoformat(),
                         verge_uid=f"demo{i}",updated_at=int(datetime.now().timestamp()),
                         used_bytes=(43,126,75,39)[i]*1024**3,total_bytes=200*1024**3,
                         catalog=deepcopy(catalog),skipped={"暂不支持 ECH":1}))
    now = datetime.now().astimezone()
    home = dict(type="http", name="Residential", server="home.example.invalid", port=443, tls=True)
    first = dict(id="1"*32, name="设计工作室", sub=sub["id"], route="chain", target="chrome",
                 residential=home, front=fingerprint(nodes[1]), expected="192.0.2.10", last="", blocked=[],
                 tags=["工作"], service_times={"claude":{"reset":int((now+timedelta(hours=4)).timestamp())//60*60,
                 "expiry":(date.today()+timedelta(days=15)).isoformat()}})
    second = dict(id="2"*32, name="研究与写作", sub=sub["id"], route="subscription", target="gpt_web",
                  residential=None, front="", expected="", last="", blocked=[], tags=["个人"],
                  service_times={"gpt":{"expiry":(date.today()+timedelta(days=3)).isoformat()}}, avatar="jade")
    third = dict(id="3"*32,name="学习笔记",sub="",route="residential",target="gemini_web",
                 residential=dict(home,server="demo.example.invalid"), front="", expected="198.51.100.5",
                 last="",blocked=[],tags=["个人"],avatar="violet")
    return dict(accounts=[first,second,third],selected=first["id"],subscriptions=subs, privacy=False)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    parser.add_argument("--width",type=int,default=1150)
    parser.add_argument("--height",type=int,default=795)
    parser.add_argument("--showcase", action="store_true",
                        help="Capture the five main content views for the project README.")
    args=parser.parse_args()
    out=args.output.resolve()
    out.mkdir(parents=True,exist_ok=True)
    # Show a shared Codex installation as an example, independent of the local registry.
    with (tempfile.TemporaryDirectory() as tmp,
          patch("claude_net.desktop_option.registered_packages", return_value=("OpenAI.Codex_Demo",))):
        os.environ["LOCALAPPDATA"]=tmp
        app=QApplication.instance() or QApplication([])
        app.setQuitOnLastWindowClosed(False)
        app.setStyle("Fusion")
        w=MainWindow(DemoStore(sample()))
        w.setAttribute(Qt.WA_ShowWithoutActivating)
        w.resize(args.width,args.height)
        w.show()
        def shot(widget,key):
            app.processEvents()
            if widget.focusWidget():
                widget.focusWidget().clearFocus()
            QTest.qWait(65)
            app.processEvents()
            if widget == w:
                print(key, "H", w.scroll.horizontalScrollBar().maximum(),"V",w.scroll.verticalScrollBar().maximum())
            if not widget.grab().save(str(out/(key+".png"))):
                raise OSError(key)
        try:
            if args.showcase:
                for page, key in ((0, "overview"), (7, "accounts"), (5, "routes"),
                                  (6, "nodes"), (2, "checks")):
                    w.goto(page)
                    app.processEvents()
                    shot(w.scroll.widget(), key)
                return
            for page, key in ((0,"overview"),(7,"accounts"),(5,"routes"),(6,"nodes"),(11,"residential"),
                              (4,"advanced"),(3,"connections"),(1,"traffic"),(2,"checks"),(9,"settings"),
                              (8,"services"),(10,"guide")):
                w.goto(page)
                shot(w,key)
                if page==6:
                    sub=w.state["subscriptions"][0]
                    d=import_details(w,sub)
                    shot(d,"subscription_details")
                    d.accept()
                    d=unavailable_dialog(w,sub["catalog"][4])
                    shot(d,"unavailable")
                    d.accept()
            w.environment_tab="sites"
            w.goto(2)
            shot(w,"sites")
            w.goto(0)
            def login_shot():
                d=app.activeModalWidget()
                if isinstance(d,QDialog):
                    try:shot(d,login_name)
                    finally:d.reject()
            for target, page_name, login_name in (("chrome", None, "login"),
                                                   ("gemini_web","gemini","google_login"),
                                                   ("gpt_web","chatgpt","gpt_login")):
                assert w.change_target(target)
                if page_name:
                    shot(w, page_name)
                QTimer.singleShot(80,login_shot)
                w.login_review()
            stack = QStackedWidget()
            view = QWidget()
            stack.addWidget(view)
            guest = LinkedSite(stack, view)
            stack.resize(620,380)
            stack.show()
            guest.offer(QUrl("https://example.org/"))
            assert stack.currentWidget() == guest
            shot(stack, "external")
            guest.dismiss()
            stack.close()
            wizard=SetupWizard(w,w.state)
            wizard.show()
            wizard.name.setText("创意工作室")
            shot(wizard,"name")
            wizard.next_step()
            wizard.route_cards["chain"].click()
            shot(wizard,"wizard")
            wizard.next_step()
            shot(wizard,"fields")
            wizard.previous_step()
            wizard.route_cards["subscription"].click()
            wizard.next_step()
            wizard.next_step()
            assert wizard.step == 3
            shot(wizard,"review")
            wizard.reject()
            w.goto(10)
            d=w.open_guide("start")
            shot(d,"detail")
            d.reject()
            empty=MainWindow(DemoStore({"accounts":[],"subscriptions":[],"selected":""}))
            empty.resize(args.width,args.height)
            empty.show()
            shot(empty,"welcome")
            empty.close()
        finally:
            w.close()


if __name__ == "__main__":
    main()
