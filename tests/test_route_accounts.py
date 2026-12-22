"""Route shape, account migration and process isolation in the manager UI."""
import os
import sys
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from claude_net.model import candidates, make_account, validate_owners, uid
from claude_net.window import MainWindow


class RouteAccounts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        self.sub=dict(id=uid(),name="示例",source="file",value="",nodes=[{"name":"example","type":"http",
                                                   "server":"upstream.example","port":443}])
        self.legacy=self.make("chain")
        self.legacy.pop("route")
        self.legacy.update(target="chrome",web_browser="Chrome",interval=120,blocked=["example.org"],last="previous")

    def make(self,route,existing=None):
        return make_account("QA",self.sub["id"],"HTTPS","sample.example",443,"sample","test-only",
                            "" if route=="subscription" else "1.1.1.1","fp",existing,route=route)

    def state(self,a):
        return dict(accounts=[a],selected=a["id"],subscriptions=[self.sub] if a.get("sub") else [])

    def window(self,a):
        store=Mock()
        store.load.return_value=self.state(a)
        w=MainWindow(store)
        self.addCleanup(w.close)
        return w

    def test_transition_drops_inapplicable_credentials_and_previous_selection(self):
        validate_owners(self.state(self.legacy))
        sub=self.make("subscription",self.legacy)
        self.assertIsNone(sub["residential"])
        self.assertEqual((sub["expected"],sub["last"]),("",""))
        self.assertNotIn("test-only",repr(sub))
        home=self.make("residential",sub)
        self.assertEqual([home[k] for k in ("sub","front","last")],["","",""])
        self.assertEqual(candidates(home,None),[None])
        for a in [sub,home]:
            validate_owners(self.state(a))
            for key in ("id","target","interval","blocked","web_browser"):
                self.assertEqual(a[key],self.legacy[key])

    def test_unknown_or_ambiguous_route_fails_closed(self):
        for row in [dict(self.legacy,route="auto"),dict(self.legacy,route="residential"),
                    dict(self.legacy,route="subscription"),dict(self.legacy,sub=""),
                    dict(self.make("residential"),residential=None)]:
            with self.assertRaises(ValueError):
                validate_owners(self.state(row))
        with self.assertRaises(ValueError):
            self.make("unsupported")

    def test_home_account_and_preview_for_all_routes(self):
        for route in ("chain","subscription","residential"):
            w=self.window(self.make(route))
            for page in (0,4,5,6,7):
                w.goto(page)
                text=" ".join(l.text() for l in w.scroll.widget().findChildren(QLabel))
                self.assertNotIn("缺少订阅",text)
                self.assertNotIn("test-only",text)
                if page==0:
                    self.assertIn("订阅出口" if route=="subscription" else "家宽出口",text)
                if route=="subscription" and page==7:
                    self.assertIn("每次启动锁定 IP",text)

    @unittest.skipIf(sys.platform == "darwin", "No embedded Win32 renderer on Mac")
    def test_inline_direct_has_no_route_dependency_or_session_crossover(self):
        w=self.window(self.make("subscription"))
        with patch("claude_net.inline_panel.InlineHost.start", lambda host:None):
            w.goto(8)
            h=w.inline_host
            self.assertEqual((h.index,h.port),(6,0))
            w.draw()
            self.assertIs(w.inline_host,h)
            w.goto(2)
            self.assertTrue(h.closed)
            self.assertIsNone(w.inline_host)
            w.show_inline(4)
            self.assertIsNone(w.inline_host)
            with patch.object(w,"session") as session:
                session.active=True
                w.route_token=object()
                w.mode="up"
                w.port=43101
                w.exit_generation=1
                w.actual="1.1.1.1"
                w.account_id=w.state["selected"]
                w.draw()
                w.scroll.widget().findChild(QPushButton,"hubTab_sites").click()
                buttons={b.text():b for b in w.scroll.widget().findChildren(QPushButton)}
                buttons["IPPure"].click()
                h=w.inline_host
                self.assertEqual((h.index,h.port),(4,w.port))
                w.on_event("sockets",dict(summary="本机"))
                self.assertIs(w.inline_host,h)
                w.show_inline(6)
                self.assertIs(w.inline_host,h)
                w.show_inline(5)
                self.assertTrue(h.closed)
                h=w.inline_host
                self.assertEqual(h.index,5)
                session.is_verified.return_value=False
                w.draw()
                self.assertTrue(h.closed)
                self.assertIsNone(w.inline_host)
                session.is_verified.return_value=True
                w.show_inline(5)
                h=w.inline_host
                w.on_event("lost",dict(message="test"))
                self.assertIsNone(w.inline_host)
                self.assertTrue(h.closed)
                w.mode="idle"
                w.route_token=None
                session.request.assert_not_called()
