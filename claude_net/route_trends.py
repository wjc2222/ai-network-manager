"""Bounded route outcomes and their per-account, sample-indexed charts."""
from datetime import datetime
from html import escape

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QBoxLayout, QFrame, QSizePolicy, QVBoxLayout, QWidget

from .theme import label, row


LIMIT = 60
_RESULTS = {"passed": "通过", "failed": "核验失败", "mismatch": "出口不符", "lost": "线路中断"}
_BLUE, _GREEN, _RED = "#5064D9", "#13947F", "#CC623D"


def sanitize_samples(value):
    """Keep only the three permitted fields, in arrival order (including clock resets)."""
    if not isinstance(value, list):
        return []
    clean = []
    for sample in reversed(value):
        if not isinstance(sample, dict):
            continue
        stamp, result = sample.get("at"), sample.get("result")
        if (type(stamp) is not int or not 946684800 <= stamp < 4102444800
                or not isinstance(result, str) or result not in _RESULTS):
            continue
        ms = sample.get("latency_ms")
        if result != "passed" or type(ms) is not int or not 0 <= ms <= 600000:
            ms = None
        clean.append({"at": stamp, "result": result, "latency_ms": ms})
        if len(clean) == LIMIT:
            break
    clean.reverse()
    return clean


def summary(samples):
    data = sanitize_samples(samples)
    passed = sum(s["result"] == "passed" for s in data)
    return dict(count=len(data), passed=passed,
                rate=round(100 * passed / len(data)) if data else None,
                latency_ms=data[-1]["latency_ms"] if data else None)


def _positions(count, left, right):
    if count <= 1:
        return [right]
    return [left + (right-left)*i/(count-1) for i in range(count)]


def _curve(p, xs, samples, top, bottom, *, small=False):
    """Break the stroke at every missing measurement, including a failed probe."""
    peak = max((s["latency_ms"] or 0 for s in samples), default=0) or 1
    blue = QColor(_BLUE)
    gradient = QLinearGradient(0, top, 0, bottom)
    gradient.setColorAt(0, QColor(80, 100, 217, 45))
    gradient.setColorAt(1, QColor(80, 100, 217, 3))
    path = QPainterPath()
    for i, (x, sample) in enumerate(zip(xs, samples)):
        ms = sample["latency_ms"]
        if ms is None:
            if sample["result"] != "passed":
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(_RED))
                p.drawEllipse(QPointF(x, bottom), 1.6 if small else 2.8, 1.6 if small else 2.8)
            continue
        point = QPointF(x, bottom - ms / peak * (bottom-top))
        if path.elementCount() == 0:
            path.moveTo(point)
            first = point
        else:
            path.lineTo(point)
        if i+1 < len(samples) and samples[i+1]["latency_ms"] is not None:
            continue
        if path.elementCount() > 1:
            fill = QPainterPath(path)
            fill.lineTo(x, bottom)
            fill.lineTo(first.x(), bottom)
            fill.closeSubpath()
            p.fillPath(fill, gradient)
            p.setPen(QPen(blue, 1.6 if small else 2.1, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
        p.setPen(Qt.NoPen if small else QPen(QColor("white"), 1.3))
        p.setBrush(blue)
        radius = 2 if small else 3.8
        p.drawEllipse(point, radius, radius)
        path = QPainterPath()


class MiniTrend(QWidget):
    def __init__(self, samples=None, parent=None):
        super().__init__(parent)
        self.setFixedSize(80, 24)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.set_samples(samples)

    def set_samples(self, samples):
        self.samples = sanitize_samples(samples)[-18:]
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            if not self.samples:
                p.setPen(QPen(QColor("#C8D1E0"), 1, Qt.DashLine))
                p.drawLine(3, self.height()//2, self.width()-3, self.height()//2)
                return
            xs = _positions(len(self.samples), 3, self.width()-3)
            _curve(p, xs, self.samples, 3, self.height()-3, small=True)


class RouteTrend(QWidget):
    """Two aligned tracks. The slots are checks, not uniform time intervals."""
    detailChanged = Signal(str)
    _help = ("延迟为两个出口探测站的每站平均 HTTPS 响应耗时，含建连与 TLS 握手，非 Ping。\n"
             "稳定性为最近最多 60 次记录的通过率，核验失败、出口不符和断线均计入。\n"
             "横向按记录顺序排列。点击或用左右键选择，按 Esc 回到最新。")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("routeTrend")
        self.setMouseTracking(True)
        self.setFixedHeight(87)
        self.samples = []
        self.selected_index = self._hover = None
        self._owner = None
        self.setAccessibleName("线路延迟与稳定性趋势")
        self.stats = summary([])
        self.setCursor(Qt.ArrowCursor)
        self._refresh()

    def set_account(self, account):
        owner = account.get("id") if account else None
        data = sanitize_samples(account.get("route_samples")) if account else []
        if self._owner == owner and self.samples == data:
            return
        if self.selected_index is not None:
            # Preserve a pinned sample while automatic checks append or evict old entries.
            pin = self.samples[self.selected_index]
            if self._owner != owner or pin not in data:
                self.selected_index = None
            elif self.selected_index >= len(data) or data[self.selected_index] != pin:
                self.selected_index = data.index(pin)
        self._owner, self.samples = owner, data
        self.stats = summary(data)
        self._hover = None
        self.setCursor(Qt.PointingHandCursor if data else Qt.ArrowCursor)
        self.setFocusPolicy(Qt.StrongFocus if data else Qt.NoFocus)
        self._refresh()

    def _index(self):
        if self._hover is not None:
            return self._hover
        return self.selected_index if self.selected_index is not None else len(self.samples)-1

    def _refresh(self):
        if self.samples:
            i = self._index()
            sample = self.samples[i]
            stamp = datetime.fromtimestamp(sample["at"]).strftime("%Y-%m-%d %H:%M:%S")
            detail = f"第 {i+1} 次   ·   {stamp}   ·   {_RESULTS[sample['result']]}"
            ms = sample["latency_ms"]
            timing = f"{ms} ms" if ms is not None else "无有效耗时"
            description = f"{detail}，{timing}。稳定性 {self.stats['rate']}%。"
        else:
            detail = ""
            description = "核验出口后显示趋势" if self._owner else "选择账号后查看线路趋势"
        self.detailChanged.emit(detail)
        self.setToolTip(description + "\n" + self._help)
        self.setAccessibleDescription(description + self._help)
        self.update()

    def _xs(self):
        return _positions(len(self.samples), 154, self.width()-11)

    def _nearest(self, event):
        x = event.position().x()
        if not self.samples or x < 139:
            return None
        xs = self._xs()
        return min(range(len(xs)), key=lambda i: abs(xs[i]-x))

    def mouseMoveEvent(self, event):
        index = self._nearest(event)
        if index != self._hover:
            self._hover = index
            self._refresh()

    def leaveEvent(self, event):
        self._hover = None
        self._refresh()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.samples:
            self.selected_index = self._nearest(event)
            self._hover = None
            self._refresh()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key_Escape and self.selected_index is None and self._hover is None:
            return super().keyPressEvent(event)
        if not self.samples or key not in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Home, Qt.Key_End, Qt.Key_Escape):
            return super().keyPressEvent(event)
        self._hover = None
        last = len(self.samples)-1
        self.selected_index = {Qt.Key_Left: max(0, self._index()-1),
                               Qt.Key_Right: min(last, self._index()+1),
                               Qt.Key_Home: 0, Qt.Key_End: last, Qt.Key_Escape: None}[key]
        self._refresh()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            extra = max(0, self.height()-87)
            baseline = 57 + extra
            rect = QRectF(139, 1, self.width()-140, self.height()-2)
            p.setPen(QPen(QColor("#8495E7"), 1.5) if self.hasFocus() else Qt.NoPen)
            p.setBrush(QColor("#F6F8FD"))
            p.drawRoundedRect(rect, 9, 9)
            font = p.font()
            font.setPixelSize(12)
            p.setFont(font)
            p.setPen(QColor("#61708A"))
            p.drawText(1, 15 + extra//4, "所选 HTTPS 响应")
            p.drawText(1, 61 + 3*extra//4, f"近 {len(self.samples)} 次通过率" if self.samples else "核验通过率")
            if not self.samples:
                p.drawText(rect, Qt.AlignCenter, "核验出口后显示趋势" if self._owner else "选择账号后查看线路趋势")
            ms = self.samples[self._index()]["latency_ms"] if self.samples else None
            rate = self.stats["rate"]
            font.setPixelSize(21 if extra else 18)
            font.setWeight(font.Weight.DemiBold)
            p.setFont(font)
            p.setPen(QColor(_BLUE))
            p.drawText(1, 37 + extra//3, f"{ms} ms" if ms is not None else "—")
            p.setPen(QColor("#374c70"))
            p.drawText(1, 82 + 5*extra//6, f"{rate}%" if rate is not None else "—")
            if not self.samples:
                return
            xs = self._xs()
            p.setPen(QPen(QColor("#E1E7F3"), 1))
            for y in (11.5, 34.5 + extra/2, baseline+.5):
                p.drawLine(QPointF(154, y), QPointF(xs[-1], y))
            if len(xs) == 1:
                font.setPixelSize(12)
                font.setWeight(font.Weight.Normal)
                p.setFont(font)
                p.setPen(QColor("#61708A"))
                p.drawText(QPointF(158, 28), "再次核验后可比较变化")
            _curve(p, xs, self.samples, 11, baseline)
            # Each outcome has one glyph. Short amber marks also distinguish failures by shape.
            width = min(13, (xs[1]-xs[0]) * .70) if len(xs)>1 else 13
            p.setPen(Qt.NoPen)
            for x, sample in zip(xs, self.samples):
                passed = sample["result"] == "passed"
                p.setBrush(QColor(_GREEN if passed else _RED))
                height = 10 if passed else 4
                p.drawRoundedRect(QRectF(x-width/2, 77+extra-height, width, height), 2, 2)
            i = self._index()
            x = xs[i]
            p.setPen(QPen(QColor("#9FAFDF"), 1, Qt.DashLine))
            p.drawLine(QPointF(x, 6), QPointF(x, 80+extra))
            if ms is not None:
                peak = max(s["latency_ms"] or 0 for s in self.samples) or 1
                y = baseline - ms / peak * (baseline - 11)
                p.setPen(QPen(QColor("white"), 1.6))
                p.setBrush(QColor(_BLUE))
                p.drawEllipse(QPointF(x, y), 4.3, 4.3)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor("#5268B8"), 1.2))
            p.drawRoundedRect(QRectF(x-width/2-2, 65+extra, width+4, 14), 3, 3)


class TrendPanel(QFrame):
    """A read-only account view. Opening it never changes the active route."""
    def __init__(self, account, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        box = QVBoxLayout(self)
        box.setContentsMargins(18, 11, 18, 12)
        box.setSpacing(7)
        self.name = label("", "sub")
        self.name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.name.installEventFilter(self)
        self.detail = label("", "sub")
        self.detail.setObjectName("trendDetail")
        self.heading = QBoxLayout(QBoxLayout.LeftToRight)
        self.heading.setSpacing(5)
        title = row(label("线路延迟与稳定性", "section"), self.name)
        title.setStretch(1, 1)
        self.heading.addLayout(title, 1)
        self.heading.addWidget(self.detail)
        box.addLayout(self.heading)
        self.chart = RouteTrend()
        self.chart.detailChanged.connect(self.detail.setText)
        box.addWidget(self.chart)
        self.set_account(account)

    def set_account(self, account):
        self._name = account["name"] if account else ""
        self.name.setToolTip(f"<qt>{escape(self._name)}</qt>" if self._name else "")
        self.chart.set_account(account)
        self._elide_name()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = self.width() < 545
        self.heading.setDirection(QBoxLayout.TopToBottom if compact else QBoxLayout.LeftToRight)
        self.heading.setSpacing(5 if compact else 16)
        self.detail.setWordWrap(self.width() < 325)

    def eventFilter(self, watched, event):
        if watched is self.name and event.type() == QEvent.Resize:
            self._elide_name()
        return super().eventFilter(watched, event)

    def _elide_name(self):
        self.name.setText(self.name.fontMetrics().elidedText(self._name, Qt.ElideRight, self.name.width()))
