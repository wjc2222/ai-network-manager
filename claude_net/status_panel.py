"""Resolution-independent network status art for the native dashboard."""
from math import sin, cos, pi
from PySide6.QtCore import Qt, QPointF, QRectF
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QLinearGradient, QRadialGradient
from PySide6.QtWidgets import QFrame


class StatusPanel(QFrame):
    def __init__(self, mode, service=None):
        super().__init__()
        self.mode = mode
        self.service = service
        self.setMinimumHeight(185)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        bounds = QPainterPath()
        bounds.addRoundedRect(QRectF(0, 0, w, h), 19, 19)
        p.setClipPath(bounds)
        bg = QLinearGradient(0, h, w, 0)
        start, middle, end, seal, idle_ink = {
            "OpenAI": ("#102e39", "#135660", "#258879", "#19605e", "#adf8e1"),
            "Claude": ("#202943", "#46406c", "#a36065", "#694560", "#ffdbc5"),
            "Google": ("#172c56", "#354d99", "#705fc7", "#414c9c", "#d0e1ff"),
        }.get(self.service, ("#1a2848", "#354a7f", "#5160a0", "#3e4b77", "#c4cfff"))
        bg.setColorAt(0, QColor(start))
        bg.setColorAt(.62, QColor(middle))
        bg.setColorAt(1, QColor(end))
        p.fillPath(bounds, bg)
        live = self.mode == "up"
        warn = self.mode in ("failed", "lost", "stop_failed")
        color = QColor("#a3f2d8" if live else "#ffc09c" if warn else idle_ink)
        center = QPointF(w - min(177, w * .215), h / 2)
        p.translate(center)
        radius = min(0.35 * w, 285)
        glow = QRadialGradient(0, 0, radius)
        def ink(alpha):
            c = QColor(color); c.setAlpha(alpha); return c
        glow.setColorAt(0, ink(60))
        glow.setColorAt(.72, ink(10))
        glow.setColorAt(1, ink(0))
        p.fillRect(QRectF(-radius, -radius, radius * 2, radius * 2), glow)
        p.setPen(Qt.NoPen)
        p.setBrush(Qt.NoBrush)
        for r, alpha in [(61,68),(90,48),(119,28),(148,15)]:
            p.setPen(QPen(ink(alpha), 1))
            p.drawEllipse(QPointF(), r, r)
        p.save()
        # Smooth vector strands converge around the verified route.
        for j in range(14):
            p.setPen(QPen(ink(77-j*4), 1.0))
            path = QPainterPath(QPointF(-w*.43, h*.61 + 3*j))
            path.cubicTo(-w*.19, h*.55-j*7, -65, 45+j*5, 24, -6+j*2)
            path.cubicTo(102, -55+j, 154, -38+j*6, 300, -h*.8+j*6)
            p.drawPath(path)
        p.restore()
        for r, angle in [(61, .53), (90, 3.65), (119, -.58), (148, 2.77)]:
            pt = QPointF(r*cos(angle), r*sin(angle))
            p.setPen(Qt.NoPen)
            p.setBrush(ink(32)); p.drawEllipse(pt, 7, 7)
            p.setBrush(ink(230)); p.drawEllipse(pt, 2.7, 2.7)
        p.setPen(QPen(ink(110), 1.2)); p.setBrush(QColor(seal))
        p.drawEllipse(QPointF(), 45, 45)
        p.setPen(QPen(ink(66), 1))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(), 50, 50)
        p.setPen(QPen(ink(245), 2.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(ink(22))
        path = QPainterPath(QPointF(0,-23))
        path.cubicTo(-8,-18,-15,-17,-20,-16)
        path.lineTo(-20,-2)
        path.cubicTo(-20,10,-12,19,0,24)
        path.cubicTo(12,19,20,10,20,-2)
        path.lineTo(20,-16)
        path.cubicTo(15,-17,8,-18,0,-23)
        p.drawPath(path)
        p.setBrush(Qt.NoBrush)
        if live:
            p.drawLine(-9, 0, -2, 7); p.drawLine(-2, 7, 10, -6)
        elif warn:
            p.drawLine(0,-9,0,2); p.drawPoint(0,9)
        else:
            for x in (-8, 0, 8): p.drawEllipse(QPointF(x, 0), 1, 1)
        p.end()
