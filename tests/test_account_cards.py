"""Account overview regression tests and native Windows screenshots with synthetic data.

Preview live cards from source using an output directory:
    python -B tests/test_account_cards.py --capture <preview-directory>
"""
import os
import sys
import tempfile
import unittest
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

if "--capture" in sys.argv:
    os.environ["QT_QPA_PLATFORM"] = "windows"
else:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QEvent, QPoint, QSize, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (QApplication, QComboBox, QLabel, QLineEdit, QPushButton,
                               QStyle, QStyleOptionComboBox, QWidget)
from PySide6.QtGui import QTextDocument

from claude_net.entitlements import display_time
from claude_net.model import make_account
from claude_net.window import MainWindow


def example_state():
    now = datetime.now().astimezone().replace(second=0, microsecond=0)
    sub = {
        "id": "a" * 32,
        "name": "工作订阅",
        "source": "file",
        "value": "",
        "nodes": [{"name": "示例 A", "type": "http", "server": "example.invalid", "port": 80}],
    }
    specs = (
        ("设计工作室", "chain", "chrome"),
        ("研究与写作", "subscription", "gemini_web"),
        ("开发与测试", "residential", "antigravity"),
        ("studio.research.archive@sample-workspace.example", "chain", "browser"),
    )
    accounts = []
    for i, (name, route, target) in enumerate(specs):
        account = make_account(
            name, sub["id"], "HTTPS", "private.example.invalid", 443,
            "example-user", "example-pass", "" if route == "subscription" else "1.1.1.1",
            route=route,
        )
        account["id"] = str(i + 1) * 32
        account["target"] = target
        accounts.append(account)
    accounts[0]["service_times"] = {
        "claude": {"reset": int((now + timedelta(hours=2, minutes=45)).timestamp()),
                   "expiry": (now + timedelta(days=18)).date().isoformat()},
        "gemini": {"expiry": (now + timedelta(days=21)).date().isoformat()},
    }
    accounts[1]["service_times"] = {
        "gemini": {"reset": int((now + timedelta(hours=5, minutes=20)).timestamp()),
                   "expiry": int((now + timedelta(hours=19)).timestamp())},
    }
    accounts[2]["service_times"] = {
        "antigravity": {"reset": int((now + timedelta(days=1, minutes=45)).timestamp())},
    }
    return {"accounts": accounts, "selected": accounts[0]["id"], "subscriptions": [sub], "privacy": True}


class SampleStore:
    """A memory-only data store that never opens the real profile database."""
    def __init__(self, state):
        self.state = deepcopy(state)

    def load(self):
        return deepcopy(self.state)

    def save(self, state):
        self.state = deepcopy(state)


def settle():
    QApplication.processEvents()
    QTest.qWait(80)
    QApplication.processEvents()


def visible_cards(window):
    return [card for card in window.scroll.widget().findChildren(QWidget, "accountTile")
            if card.isVisible()]


def positions(window):
    viewport = window.scroll.viewport()
    return [card.mapTo(viewport, QPoint()) for card in visible_cards(window)]


def open_window(state):
    window = MainWindow(SampleStore(state))
    if state.get("accounts"):
        window.goto(7)  # Directory fixtures intentionally exercise the account module.
    window.setAttribute(Qt.WA_ShowWithoutActivating, True)
    window.show()
    settle()
    return window


def close_window(window):
    window.force_exit = True
    window.close()
    window.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)


class AccountCards(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.data = example_state()
        self.w = open_window(self.data)
        self.addCleanup(close_window, self.w)

    def by_account(self, index):
        key = self.data["accounts"][index]["id"]
        return next(w for w in visible_cards(self.w) if w.property("accountId") == key)

    def test_find_shortcut_from_sidebar_and_escape_keep_the_route_filter(self):
        self.w.activateWindow()
        QApplication.processEvents()
        page = self.w.scroll.widget()
        routes = page.findChild(QComboBox, "accountRouteFilter")
        search = page.findChild(QLineEdit, "accountSearch")
        routes.setCurrentIndex(routes.findData("chain"))
        search.setText("studio")
        self.w.nav[7].setFocus()
        QTest.keyClick(self.w.nav[7], Qt.Key_F, Qt.ControlModifier)
        self.assertTrue(search.hasFocus())
        self.assertEqual(search.selectedText(), "studio")
        QTest.keyClick(search, Qt.Key_Escape)
        self.assertEqual(search.text(), "")
        self.assertEqual(routes.currentData(), "chain")
        self.assertEqual(len(visible_cards(self.w)), 2)

    def test_card_icons_and_sidebar_brand_redraw_for_display_scale_and_current_product(self):
        card = self.by_account(0)
        mark = card.mark
        calendar = card.calendar
        before_mark, before_calendar = mark.glyph.cacheKey(), calendar.glyph.cacheKey()
        card.selector.setCurrentIndex(card.selector.findData("gpt"))
        self.assertNotEqual(mark.glyph.cacheKey(), before_mark)
        card.account["service_times"]["gpt"] = {"expiry": datetime.now().date().isoformat()}
        card.update_times()
        self.assertNotEqual(calendar.glyph.cacheKey(), before_calendar)
        self.assertEqual(mark.size(), QSize(30, 30))
        self.assertEqual(mark.alignment(), Qt.AlignCenter)
        self.assertEqual(mark.glyph_size, QSize(19, 19))
        self.assertIn("border-radius:8px", mark.styleSheet())

        logo = self.w.findChild(QLabel, "sidebarBrandIcon")
        self.assertIsNotNone(logo)
        self.assertEqual(logo.glyph_size, QSize(39, 39))
        field_icons = card.findChildren(QLabel, "tileIcon")
        self.assertIn(calendar, field_icons)
        self.assertEqual(len(field_icons), 5)
        for field in (mark, *field_icons, logo):
            for scale in (1.25, 3):
                with self.subTest(name=field.objectName(), size=field.glyph_size, scale=scale):
                    expected = field.glyph.pixmap(field.glyph_size, scale)
                    with patch.object(field, "devicePixelRatioF", return_value=scale), patch.object(
                            field, "setPixmap", wraps=field.setPixmap) as update:
                        QApplication.sendEvent(field, QEvent(QEvent.DevicePixelRatioChange))
                    update.assert_called_once()
                    rendered = update.call_args.args[0]
                    self.assertEqual(rendered.size(), field.glyph_size * scale)
                    self.assertAlmostEqual(rendered.devicePixelRatioF(), scale)
                    self.assertEqual(rendered.toImage(), expected.toImage())

    def test_startup_and_responsive_columns(self):
        self.assertEqual(self.w.navindex, 7)
        for width, height, columns in ((1260, 850, 2), (890, 650, 1), (1080, 790, 2), (1680, 850, 2)):
            with self.subTest(width=width):
                self.w.resize(width, height)
                settle()
                points = positions(self.w)
                self.assertEqual(len(points), 4)
                self.assertEqual(len({p.x() for p in points}), columns)
                self.assertEqual(len({p.y() for p in points}), (len(points) + columns - 1) // columns)
                self.assertEqual(self.w.scroll.horizontalScrollBar().maximum(), 0)
                for card in visible_cards(self.w):
                    for widget in card.findChildren(QLabel) + card.findChildren(QPushButton):
                        if widget.isVisibleTo(card) and widget.window() == self.w:
                            origin = widget.mapTo(card, QPoint())
                            self.assertGreaterEqual(origin.x(), 0)
                            self.assertGreaterEqual(origin.y(), 0)
                            self.assertLessEqual(origin.x() + widget.width(), card.width() + 1)
                            self.assertLessEqual(origin.y() + widget.height(), card.height() + 1)
                            if isinstance(widget, QLabel) and widget.text() and not widget.wordWrap():
                                self.assertGreaterEqual(widget.contentsRect().height() + 1,
                                                        widget.fontMetrics().height(), widget.objectName())
        self.w.resize(1080, 790)
        settle()
        title = self.by_account(3).findChild(QLabel, "cardName")
        self.assertEqual(title.accessibleName(), self.data["accounts"][3]["name"])
        self.assertNotEqual(title.text(), title.accessibleName())
        html = QTextDocument()
        html.setHtml(title.toolTip())
        self.assertEqual(html.toPlainText(), title.accessibleName())
        selector = self.by_account(0).findChild(QComboBox, "cardProduct")
        style = QStyleOptionComboBox()
        selector.initStyleOption(style)
        edit = selector.style().subControlRect(QStyle.CC_ComboBox, style, QStyle.SC_ComboBoxEditField, selector)
        for i in range(selector.count()):
            self.assertGreaterEqual(edit.width(), selector.fontMetrics().horizontalAdvance(selector.itemText(i)) + 3)

    def test_long_chinese_identity_can_be_read_after_elision(self):
        name = "研发协作与内部项目独立账号" * 2
        self.w.state["accounts"][0]["name"] = name
        self.w.resize(1080, 790)
        self.w.draw()
        settle()
        title = self.by_account(0).findChild(QLabel, "cardName")
        self.assertEqual(title.accessibleName(), name)
        self.assertNotEqual(title.text(), name)
        self.assertLessEqual(title.fontMetrics().horizontalAdvance(title.text()), title.contentsRect().width() + 1)
        tooltip = QTextDocument()
        tooltip.setHtml(title.toolTip())
        self.assertEqual(tooltip.toPlainText(), name)

    def test_search_route_intersection_and_zero_results(self):
        search = self.w.scroll.widget().findChild(QLineEdit, "accountSearch")
        routes = self.w.scroll.widget().findChild(QComboBox, "accountRouteFilter")
        self.assertIsNotNone(search)
        self.assertIsNotNone(routes)
        route_ix = routes.findData("residential")
        self.assertGreaterEqual(route_ix, 0)
        routes.setCurrentIndex(route_ix)
        settle()
        self.assertEqual([x.property("accountId") for x in visible_cards(self.w)],
                         [self.data["accounts"][2]["id"]])
        search.setText("找不到这个账号")
        settle()
        self.assertEqual(visible_cards(self.w), [])
        self.assertEqual(self.w.state["selected"], self.data["selected"])
        search.clear()
        routes.setCurrentIndex(0)
        search.setText("sTuDiO.RESEARCH")
        settle()
        self.assertEqual(len(visible_cards(self.w)), 1)
        self.by_account(3)
        search.clear()
        settle()
        self.assertEqual(len(visible_cards(self.w)), 4)

    def test_private_pins_and_credentials_stay_out_of_visible_text_and_tooltips(self):
        page = self.w.scroll.widget()
        self.assertEqual(self.by_account(0).findChild(QLabel, "routeDetail").text(), "HTTPS · 自动前置")
        self.assertEqual(self.by_account(1).findChild(QLabel, "routeDetail").text(), "自动选点")
        self.assertEqual(self.by_account(2).findChild(QLabel, "routeDetail").text(), "HTTPS")
        for widget in page.findChildren(QWidget):
            values = (widget.toolTip(), widget.accessibleName(), widget.accessibleDescription(),
                      widget.text() if isinstance(widget, QLabel) else "")
            for value in values:
                for secret in ("example-pass", "example-user", "private.example.invalid", "1.1.1.1"):
                    self.assertNotIn(secret, value)
        self.w.state["privacy"] = False
        self.w.draw()
        settle()
        self.assertIn("1.1.1.1", self.by_account(0).findChild(QLabel, "accountPin").text())

    def test_times_and_service_view_belong_to_individual_cards(self):
        first = self.by_account(0)
        owner = self.data["accounts"][0]
        second_before = self.by_account(1).findChild(QLabel, "cardResetTime").text()
        self.assertEqual(first.findChild(QLabel, "cardResetTime").text(),
                         display_time("reset", owner["service_times"]["claude"]["reset"])[0])
        select = first.findChild(QComboBox, "cardProduct")
        select.setCurrentIndex(select.findData("gemini"))
        settle()
        first = self.by_account(0)
        self.assertEqual(first.findChild(QLabel, "cardExpiryTime").text(), owner["service_times"]["gemini"]["expiry"])
        self.assertFalse(first.findChild(QLabel, "cardResetTime").text())
        self.assertEqual(first.findChild(QLabel, "cardResetRemaining").text(), "未记录")
        self.assertEqual(self.w.state["selected"], owner["id"])
        self.assertEqual(self.w.selected()["target"], owner["target"])
        self.assertTrue(second_before)
        self.assertEqual(self.by_account(1).findChild(QLabel, "cardResetTime").text(), second_before)

    def test_measured_exit_is_limited_to_the_live_account(self):
        window = self.w
        window.mode = "up"
        window.account_id = self.data["selected"]
        window.actual = "203.0.113.64"
        for private in (True, False):
            window.state["privacy"] = private
            window.draw()
            settle()
            own = self.by_account(0).findChild(QLabel, "accountPin").text()
            self.assertIn("实测", own)
            self.assertEqual(self.by_account(0).findChild(QLabel, "networkStatus").text(), "出口已验证")
            self.assertEqual(self.by_account(1).findChild(QLabel, "networkStatus").text(), "出口待验证")
            self.assertEqual(window.actual in own, not private)
            self.assertNotIn("实测", self.by_account(1).findChild(QLabel, "accountPin").text())
        window.mode = "idle"
        window.draw()
        settle()
        self.assertNotIn(window.actual, self.by_account(0).findChild(QLabel, "accountPin").text())

    def test_chatgpt_card_shares_web_and_app_dates_only_for_its_owner(self):
        account = self.w.state["accounts"][1]
        original_selection = self.w.state["selected"]
        stamp = int(datetime(2030, 7, 12, 10, 30).astimezone().timestamp())
        account["service_times"]["gpt"] = {"reset": stamp, "expiry": "2030-08-29"}
        for target in ("gpt_web", "gpt_chrome", "gpt_app"):
            account["target"] = target
            self.w.draw()
            settle()
            tile = self.by_account(1)
            selector = tile.findChild(QComboBox, "cardProduct")
            self.assertEqual(selector.currentText(), "ChatGPT")
            self.assertEqual(tile.findChild(QLabel, "cardExpiryTime").text(), "2030-08-29")
            self.assertEqual(tile.findChild(QLabel, "cardResetTime").text(), display_time("reset", stamp)[0])
            self.assertEqual(self.w.state["selected"], original_selection)
        first = self.by_account(0)
        selector = first.findChild(QComboBox, "cardProduct")
        selector.setCurrentIndex(selector.findData("gpt"))
        settle()
        self.assertEqual(first.findChild(QLabel, "cardResetRemaining").text(), "未记录")
        self.assertEqual(first.findChild(QLabel, "cardExpiryRemaining").text(), "未记录")
        self.assertEqual(self.w.state["accounts"][0]["target"], "chrome")

    def test_reset_calendar_marks_recorded_local_date_across_year_boundary(self):
        self.w.resize(1080, 790)
        when = datetime(2027, 1, 1, 9, 30).astimezone()
        self.w.state["accounts"][0]["service_times"]["claude"]["reset"] = int(when.timestamp())
        self.w.draw()
        settle()
        first = self.by_account(0)
        calendar = first.findChild(QWidget, "resetWeek")
        self.assertTrue(calendar.isVisible())
        self.assertEqual(calendar.day, when.date())
        self.assertIn("2027-01-01", calendar.accessibleName())
        # Inspect the rendered indicators. Exactly the recorded weekday must stand out.
        image = calendar.grab().toImage()
        ratio = image.devicePixelRatio()
        colors = [image.pixelColor(int((i + .5) * image.width() / 7), round(4 * ratio)).rgb()
                  for i in range(7)]
        self.assertEqual(len(set(colors)), 2)
        self.assertEqual(colors.count(colors[when.weekday()]), 1)
        chooser = first.findChild(QComboBox, "cardProduct")
        chooser.setCurrentIndex(chooser.findData("gemini"))
        settle()
        self.assertFalse(calendar.isVisible())
        self.assertFalse(calendar.accessibleName())
        self.assertFalse(calendar.toolTip())
        self.w.resize(890, 650)
        for service in ("gemini", "claude"):
            chooser.setCurrentIndex(chooser.findData(service))
            settle()
            route_label = first.findChild(QLabel, "cardRoute")
            self.assertGreaterEqual(route_label.contentsRect().height(), route_label.fontMetrics().height())
            self.assertGreaterEqual(first.height(), first.layout().minimumSize().height())
        self.assertTrue(calendar.isVisible())

    def test_clicking_actions_targets_the_card_owner(self):
        other = self.data["accounts"][1]
        tile = self.by_account(1)
        with patch.object(self.w, "account_form") as form:
            tile.findChild(QPushButton, "cardConfigure").click()
            form.assert_called_once_with(existing=other)
        combo = tile.findChild(QComboBox, "cardProduct")
        combo.setCurrentIndex(combo.findData("antigravity"))
        menu = tile.findChild(QPushButton, "cardMore").menu()
        actions = {action.text(): action for action in menu.actions() if not action.isSeparator()}
        with patch.object(self.w, "edit_card_times") as edit, patch.object(self.w, "isolation_details") as details:
            actions["编辑时间"].trigger()
            edit.assert_called_once_with(other["id"], "antigravity")
            actions["隔离详情"].trigger()
            details.assert_called_once_with(other)
        self.assertEqual(self.w.state["selected"], self.data["selected"])
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"LOCALAPPDATA": tmp}):
            tile.findChild(QPushButton, "cardPrimary").click()
            settle()
            self.assertEqual(self.w.navindex, 0)
            self.assertEqual(self.w.selected()["id"], other["id"])
            self.assertEqual(self.w.mode, "idle")

    def test_empty_account_library_keeps_first_run_configuration(self):
        empty = open_window({"accounts": [], "subscriptions": [], "selected": ""})
        self.addCleanup(close_window, empty)
        self.assertEqual(empty.navindex, 0)
        empty.goto(7)
        settle()
        self.assertFalse(visible_cards(empty))
        self.assertTrue(any(b.text() == "添加账号" for b in empty.scroll.widget().findChildren(QPushButton)))


def capture(directory):
    app = QApplication.instance() or QApplication([])
    if app.platformName() != "windows":
        raise RuntimeError("Use the Windows platform for the screenshots.")
    directory.mkdir(exist_ok=True, parents=True)
    data = example_state()
    data["accounts"] = data["accounts"][:2]
    work, research = data["accounts"]
    work["name"], research["name"] = "产品工作室", "研究与写作"
    work["target"] = "gpt_app"
    work["service_times"]["gpt"] = dict(work["service_times"]["claude"])
    window = open_window(data)
    try:
        window.resize(1080, 790)
        settle()
        tiles = visible_cards(window)
        assert window.navindex == 7 and len(tiles) == 2
        assert len({p.x() for p in positions(window)}) == 2
        assert not window.scroll.horizontalScrollBar().maximum()
        # Capture the live card row and its shadows without the rest of the workspace.
        grid = window.scroll.widget().findChild(QWidget, "accountGrid")
        image = grid.grab()
        if not image.save(str(directory / "ChatGPT账号卡片.png")):
            raise RuntimeError("Failed to save the live cards.")
        print(f"Live Windows cards {tiles[0].width()}x{tiles[0].height()}, DPR {window.devicePixelRatioF()}")
    finally:
        close_window(window)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--capture"] and len(sys.argv) == 3:
        capture(Path(sys.argv[2]))
    else:
        unittest.main()
