"""Application and notification-area artwork. Render exact physical pixels at every DPI."""
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap

ICON_SIZES = (16, 20, 24, 28, 32, 36, 40, 44, 48, 56, 64, 72, 80, 96, 128, 256)
_BADGE = {"testing": "wait", "stopping": "wait", "up": "ok",
          "lost": "alert", "failed": "alert", "stop_failed": "alert"}


def _gradient(x0, y0, x1, y1, *colors):
    g = QLinearGradient(x0, y0, x1, y1)
    for i, c in enumerate(colors):
        g.setColorAt(i / (len(colors) - 1), QColor(c))
    return g


@lru_cache(maxsize=96)
def artwork(size, badge=""):
    """Small tiles have wider facets, stronger contrast and a one-pixel seam."""
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    small = size <= 24
    with QPainter(pix) as p:
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(size/64, size/64)
        p.setPen(Qt.NoPen)
        p.setBrush(_gradient(5, 1, 55, 66, "#7855fa", "#3b49d8", "#037eaf"))
        p.drawRoundedRect(QRectF(.25, .25, 63.5, 63.5), 17, 17)
        if not small:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(255, 255, 255, 70), 1.35))
            p.drawRoundedRect(QRectF(1.25, 1.25, 61.5, 61.5), 16.1, 16.1)
        p.save()
        p.translate(32, 32)
        scale = (1.085 if small else 1.0) * (.91 if badge else 1.)
        if badge:
            p.translate(-2.6, -2.4)
        p.scale(scale, scale)
        p.translate(-32, -32)

        def facet(points, brush):
            path = QPainterPath(QPointF(*points[0]))
            for x, y in points[1:]:
                path.lineTo(x, y)
            path.closeSubpath()
            p.setBrush(brush)
            p.setPen(QPen(brush, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPath(path)

        gap = 2.7 if small else 2.3
        facet([(32, 9.2), (51.6, 19.9), (32, 30.6), (12.4, 19.9)],
              _gradient(32, 10, 32, 30, "#ffffff", "#f3f6ff"))
        facet([(11.4, 24.6), (32-gap, 34.7), (32-gap, 55), (11.4, 44.6)],
              _gradient(11, 22, 27, 54, "#f4f1ff", "#a5b6ff"))
        facet([(32+gap, 34.7), (52.6, 24.6), (52.6, 44.6), (32+gap, 55)],
              _gradient(33, 31, 51, 49, "#c5fcff", "#49f0dc"))
        p.restore()
        if badge:
            center = QPointF(47, 47)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#ffffff"))
            p.drawEllipse(center, 17, 17)
            p.setBrush(QColor({"ok":"#008865", "alert":"#d73147", "wait":"#ffb429"}[badge]))
            p.drawEllipse(center, 13.7, 13.7)
            p.setPen(QPen(QColor("#543308" if badge == "wait" else "#ffffff"),
                          4.5 if small else 3.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            if badge == "alert":
                p.drawLine(47, 40, 47, 48)
                p.drawPoint(47, 54)
            else:
                line = QPainterPath()
                coords = [(40, 47), (45, 52), (54, 42)] if badge == "ok" else [(47, 39), (47, 47), (53, 50)]
                line.moveTo(*coords[0])
                for point in coords[1:]:
                    line.lineTo(*point)
                p.drawPath(line)
    return pix


@lru_cache(maxsize=10)
def _icon(size, badge):
    result = QIcon()
    for px in sorted(set(ICON_SIZES) | {size}):
        result.addPixmap(artwork(px, badge))
    return result


def brand(size=40):
    return QIcon(_icon(size, ""))


def tray_icon(mode):
    return QIcon(_icon(16, _BADGE.get(mode, "")))
