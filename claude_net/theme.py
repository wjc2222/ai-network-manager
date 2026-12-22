from PySide6.QtCore import Qt, QByteArray, QEvent, QPointF, QRectF, QSize
from PySide6.QtGui import QColor,QPen,QIcon,QPixmap,QPainter,QPainterPath,QFontDatabase,QFont,QImage
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QComboBox,QDateTimeEdit,QListView,QLineEdit,QCheckBox,QLabel,QPushButton,QFrame,QVBoxLayout,QHBoxLayout
import os
import sys
from functools import lru_cache
from pathlib import Path

from .branding import brand


FONT_OPTIONS = {"modern": "现代黑体", "system": "系统默认", "yahei": "微软雅黑 UI", "noto": "Noto Sans SC", "deng": "等线"}
if sys.platform == "darwin":
    FONT_OPTIONS = {"modern": "苹方", "system": "系统默认"}


def init_fonts(app, preference="modern"):
    """Set the Qt application font. Reapply CSS to existing windows after a switch."""
    if sys.platform == "darwin":
        font = QFontDatabase.systemFont(QFontDatabase.GeneralFont)
        if preference == "modern":
            font.setFamily("PingFang SC")
        app.setFont(font)
        app.sendPostedEvents(None, QEvent.ApplicationFontChange)
        return
    # A headless Qt backend can start without system font enumeration on Windows.
    if os.name=="nt" and not QFontDatabase.families(QFontDatabase.WritingSystem.SimplifiedChinese):
        fonts=Path(os.environ.get("WINDIR",r"C:\Windows"))/"Fonts"
        for name in ("SegUIVar.ttf","segoeui.ttf","msyh.ttc","msyhbd.ttc","NotoSansSC-VF.ttf","Deng.ttf","Dengb.ttf","seguiemj.ttf"):
            if (fonts/name).is_file():QFontDatabase.addApplicationFont(str(fonts/name))
    families = ["Segoe UI Variable", "Segoe UI", "Microsoft YaHei UI", "Noto Sans SC"]
    if preference == "modern":
        # Use the Windows variable face for numbers and Noto's native CJK shapes.
        families = ["Segoe UI Variable", "Noto Sans SC", "Microsoft YaHei UI", "Segoe UI"]
    if preference == "deng":
        families = ["DengXian", "等线"] + families
    if preference in ("yahei", "noto"):
        preferred = "Microsoft YaHei UI" if preference == "yahei" else "Noto Sans SC"
        families.remove(preferred)
        families.insert(0, preferred)
    installed = set(QFontDatabase.families())
    available = [name for name in families if name in installed]
    if available:
        font = QFont(available, 10)
        font.setHintingPreference(QFont.PreferNoHinting if preference == "modern" else QFont.PreferVerticalHinting)
        font.setStyleStrategy(QFont.PreferAntialias)
        app.setFont(font)
        # Deliver the new font before a just-created window polishes its children.
        app.sendPostedEvents(None, QEvent.ApplicationFontChange)


PATHS={
 "book":'<path d="M12 6.3C9 4.3 5.5 4.1 2.5 5v14c3.5-1.2 6.9-.7 9.5 1 2.6-1.7 6-2.2 9.5-1V5c-3-.9-6.5-.7-9.5 1.3zM12 6.3V20"/>',
 "users":'<circle cx="9" cy="8" r="3.55"/><path d="M2.6 19.8v-1.1a6.5 5 0 0 1 13 0v1.1M16 4.8a3.6 3.6 0 0 1 0 6.5m1.8 3.1q3.8 1 3.8 5.4"/>',
 "next":'<path d="M4 12h16m-6-6 6 6-6 6"/>',
 "play":'<path d="M6 5.25q0-1.69 1.67-.85l11.4 6.72q1.31.88 0 1.76L7.67 19.6Q6 20.44 6 18.75z"/>',
 "help":'<circle cx="12" cy="12" r="9"/><path d="M9 9a3.1 3.1 0 1 1 4.25 2.85q-1.25.52-1.25 2M12 17h.02"/>',
 "tag":'<path d="M4.9 3.5h6.25c.65 0 1.28.26 1.74.72l7.04 7.05a2.37 2.37 0 0 1 0 3.35l-5.31 5.31a2.37 2.37 0 0 1-3.35 0l-7.05-7.04a2.48 2.48 0 0 1-.72-1.74V4.9a1.4 1.4 0 0 1 1.4-1.4z"/><circle cx="8.25" cy="8.25" r="1.35"/>',
 "forward":'<path d="m9.25 5.5 5.73 5.66a1.18 1.18 0 0 1 0 1.68L9.25 18.5" stroke-width="2"/>',
 "bell":'<path d="M5.6 10c0-4.08 2.55-6.7 6.4-6.7s6.4 2.62 6.4 6.7v1.15c0 1.88.66 3.02 1.68 4.43.58.82.2 1.93-.86 1.93H4.78c-1.06 0-1.44-1.11-.86-1.93 1.02-1.41 1.68-2.55 1.68-4.43zM9.52 20.1a3.08 3.08 0 0 0 4.96 0M12 2v1.2"/>',
 "signal":'<path stroke-width="2.45" d="M4 19v-2.75M9.3 19v-7.25M14.7 19V8M20 19V4"/>',
 "chat":('<path d="M9.6 3.7h4.8c4.4 0 7 2.45 7 6.5v1.55c0 4.1-2.7 6.55-7 6.55h-3.2'
         'l-4.25 2.72c-.53.34-1.13-.14-1-.72l.57-2.98c-2.53-.93-3.92-2.88-3.92-5.57V10.2'
         'c0-4.05 2.6-6.5 7-6.5Z"/><path d="M7.6 9.1h8.8m-8.8 4h5.5"/>'),
 "wallet":'<rect x="3" y="5" width="18" height="14" rx="3"/><path d="M3 9h18m-13 6h4"/>',
 "spark":('<defs><linearGradient id="spark" x1="0%" y1="100%" x2="100%" y2="0%">'
          '<stop stop-color="#306cde"/><stop offset="1" stop-color="#a074ea"/></linearGradient></defs>'
          '<path fill="url(#spark)" stroke="none" d="M11.36 2.8q.64-1.8 1.28 0'
          'c1.28 4.92 3.64 7.28 8.56 8.56q1.8.64 0 1.28c-4.92 1.28-7.28 3.64-8.56 8.56'
          'q-.64 1.8-1.28 0c-1.28-4.92-3.64-7.28-8.56-8.56q-1.8-.64 0-1.28'
          'c4.92-1.28 7.28-3.64 8.56-8.56Z"/>'),
 "gravity":('<path d="M2.6 18.8c1.9 0 3.24-3.44 4.64-7.02C8.6 8.25 9.94 4.92 12 4.92'
            's3.4 3.33 4.76 6.86c1.4 3.58 2.74 7.02 4.64 7.02M7.1 14.95'
            'c2.4-2.48 7.4-2.48 9.8 0" stroke-width="2"/>'),
 "eye":('<path d="M2.4 12C4.47 7.98 7.86 5.63 12 5.63s7.53 2.35 9.6 6.37'
         'c-2.07 4.02-5.46 6.37-9.6 6.37S4.47 16.02 2.4 12Z"/><circle cx="12" cy="12" r="2.75"/>'),
 "eyeOff":('<path d="M3.12 3.12 20.88 20.88M9.27 5.98A10.4 10.4 0 0 1 12 5.63'
            'c4.14 0 7.53 2.35 9.6 6.37a15 15 0 0 1-2.48 3.45M6.09 7.88'
            'A15.24 15.24 0 0 0 2.4 12c2.07 4.02 5.46 6.37 9.6 6.37 1.47 0 2.82-.29 4.13-.87'
            'M9.44 10.98a2.75 2.75 0 0 0 3.58 3.58"/>'),
 "search":'<circle cx="10" cy="10" r="6.75"/><path d="m15 15 5.5 5.5"/>',
 "folder":'<path d="M3 7V5a2 2 0 0 1 2-2h5l3 3h6a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7zm0 2h18"/>',
 "copy":'<rect x="8" y="8" width="12" height="13" rx="2"/><path d="M15 5V3H4v13h1"/>',
 "download":'<path d="M12 3v13m-5-5 5 5 5-5M4 17v3h16v-3"/>',
 "upload":'<path d="M12 16V3m-5 5 5-5 5 5M4 17v3h16v-3"/>',
 "refresh":('<path d="M3.7 9.45A8.45 8.45 0 0 1 17.92 6.1l2.38 2.63M20.3 4.26v4.47h-4.47'
             'M20.3 14.55a8.45 8.45 0 0 1-14.22 3.35L3.7 15.27m0 4.47v-4.47h4.47"/>'),
 "scan":'<path d="M3 9V5a2 2 0 0 1 2-2h4m6 0h4a2 2 0 0 1 2 2v4m0 6v4a2 2 0 0 1-2 2h-4m-6 0H5a2 2 0 0 1-2-2v-4M4 12h4l2-4 4 8 2-4h4"/>',
 "open":'<path d="M14 4h6v6M20 4 10 14m0-10H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4"/>',
 "lock":'<rect x="4.5" y="10" width="15" height="11" rx="3"/><path d="M8 10V7a4 4 0 0 1 8 0v3m-4 4v3"/>',
 "wifi":'<path d="M2 8a16 16 0 0 1 20 0M5 12a11 11 0 0 1 14 0m-11 4a6 6 0 0 1 8 0m-4 4h.01"/>',
 "clock":'<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
 "ring":'<circle cx="12" cy="12" r="8" />',
 "app":('<defs><path id="ray" d="M-1.04 1.05-.78-8.78q.01-.56.52-.62l.55-.07'
        'q.57-.06.6.55L1.09.75Z" fill="currentColor" stroke="none"/></defs><g transform="translate(12 12)">'
        + ''.join(f'<use xlink:href="#ray" transform="rotate({angle}) scale(1 {length})"/>'
                  for angle,length in ((-7,1.04),(22,.87),(49,1.02),(77,.90),(100,1.01),(128,.89),
                                       (155,1.03),(182,.92),(211,1.00),(239,.87),(266,1.05),(293,.90),(321,1.01)))
        + '</g>'),
 "list":'<path d="M8 5h13M8 12h13M8 19h13M3 5h1m-1 7h1m-1 7h1"/>',
 "chart":'<path d="M3 20h18M6 16v-5m6 5V4m6 12V8"/>',
 "bolt":'<path d="m13 2-9 12h7l-1 8 10-13h-8z"/>',
 "route":('<circle cx="5.6" cy="5.85" r="2.3"/><circle cx="18.4" cy="18.15" r="2.3"/>'
          '<path d="M8 5.85h6.16c4.72 0 4.72 6.15 0 6.15H9.84c-4.72 0-4.72 6.15 0 6.15H16"/>'),
 "home":'<rect x="3" y="3" width="7" height="8" rx="1.3"/><rect x="14" y="3" width="7" height="5" rx="1.3"/><rect x="14" y="12" width="7" height="9" rx="1.3"/><rect x="3" y="15" width="7" height="6" rx="1.3"/>',
 "user":'<circle cx="12" cy="8" r="3.5"/><path d="M5 20v-2a7 6 0 0 1 14 0v2"/>',
 "layers":'<path d="m3 8 9-5 9 5-9 5zM3 12l9 5 9-5M3 16l9 5 9-5"/>',
 "pulse":'<path d="M2 12h5l3-7 4 14 3-7h5"/>',
 "gear":'<rect x="4" y="4" width="16" height="16" rx="4"/><path d="M8 9h8M8 15h8"/><circle cx="10" cy="9" r="1.5"/><circle cx="14" cy="15" r="1.5"/>',
 "arrow":'<path d="M4 12h15m-6-6 6 6-6 6"/>',
 "back":'<path d="M20 12H5m6-6-6 6 6 6"/>',
 "shield":('<path d="M11.37 2.91c.39-.22.87-.22 1.26 0 1.91 1.1 4.07 1.91 6.68 2.55'
           '.53.13.9.6.9 1.15v4.78c0 4.52-2.96 7.74-7.66 9.8-.35.16-.75.16-1.1 0'
           '-4.7-2.06-7.66-5.28-7.66-9.8V6.61c0-.55.37-1.02.9-1.15 2.61-.64 4.77-1.45 6.68-2.55Z"/>'
           '<path d="m8.58 11.96 2.33 2.33 4.65-4.86"/>'),
 "power":'<path d="M12 3v8M7 5.5a8 8 0 1 0 10 0"/>',
 "add":'<path d="M12 5v14M5 12h14"/>',
 "link":('<path d="M10.05 13.95a3.93 3.93 0 0 0 5.56 0l3.49-3.49a3.93 3.93 0 0 0-5.56-5.56'
          'l-1.55 1.55M13.95 10.05a3.93 3.93 0 0 0-5.56 0L4.9 13.54a3.93 3.93 0 0 0 5.56 5.56l1.55-1.55"/>'),
 "globe":'<circle cx="12" cy="12" r="9"/><ellipse cx="12" cy="12" rx="4" ry="9"/><path d="M3 12h18"/>',
 "box":'<rect x="3" y="5" width="18" height="13" rx="2"/><path d="M8 21h8m-4-3v3"/>',
 "swap":'<path d="M3 8h17l-4-4m5 12H4l4 4"/>',
 "more":'<circle cx="4" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="20" cy="12" r="1"/>',
 "check":'<path d="m4 12 5 5 11-11"/>',
}

def icon(name,color="#53625f",size=20):
    s=(f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
       f'viewBox="0 0 24 24" color="{color}" fill="none" stroke="{color}" stroke-width="1.65" '
       f'stroke-linecap="round" stroke-linejoin="round">{PATHS[name]}</svg>')
    return from_svg(s,size)


def browser_icon(exe):
    """Use the installed application's own icon without starting a browser."""
    if os.name == "nt":
        import win32gui
        import pywintypes
        try:
            large, small = win32gui.ExtractIconEx(str(exe), 0, 1)
            try:
                if large:
                    image = QImage.fromHICON(large[0])
                    if not image.isNull():
                        return QIcon(QPixmap.fromImage(image))
            finally:
                for handle in large+small:
                    if handle:win32gui.DestroyIcon(handle)
        except (pywintypes.error, OSError, ValueError, AttributeError):
            pass
    return icon("globe","#4296b8")


def from_svg(svg,size):
    # QIcon copies share native storage, but callers can still change their own copy.
    return QIcon(_render_icon(svg, size))


@lru_cache(maxsize=192)
def _render_icon(svg, size):
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    result = QIcon()
    for scale in (1.0, 1.25, 1.5, 1.75, 2.0, 2.25, 2.5, 3.0, 3.5, 4.0, 5.0):
        pixmap = QPixmap(QSize(size, size) * scale)
        pixmap.fill(Qt.transparent)
        with QPainter(pixmap) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            renderer.render(painter)
        pixmap.setDevicePixelRatio(scale)
        result.addPixmap(pixmap)
    return result


def label(s="",kind="body"):
    w=QLabel(s);w.setProperty("kind",kind);w.setTextFormat(Qt.PlainText);return w


def icon_label(name,color="#656562",size=18):
    glyph = name if isinstance(name, QIcon) else icon(name, color, size)
    return _IconLabel(glyph, size)


class _IconLabel(QLabel):
    def __init__(self, glyph, size):
        super().__init__()
        self.setProperty("kind", "body")
        self.setTextFormat(Qt.PlainText)
        self.glyph_size = QSize(size, size)
        self.setFixedSize(self.glyph_size)
        self.setGlyph(glyph)

    def setGlyph(self, glyph):
        self.glyph = glyph
        self.setPixmap(glyph.pixmap(self.glyph_size, self.devicePixelRatioF()))

    def event(self, event):
        result = super().event(event)
        if event.type() == QEvent.DevicePixelRatioChange and hasattr(self, "glyph"):
            self.setGlyph(self.glyph)
        return result


def divider():
    w=QFrame();w.setFixedHeight(1);w.setStyleSheet("background:#e1e5ef;border:0;")
    return w


def _paint_chevron(widget, rotation):
    with QPainter(widget) as painter:
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor("#566684" if widget.isEnabled() else "#a0a9bc"),
                            1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.translate(widget.width() - 17, widget.height() / 2)
        painter.rotate(rotation)
        curve = QPainterPath(QPointF(-4, -1.75))
        curve.lineTo(-0.8, 1.45)
        curve.quadTo(0, 2.25, 0.8, 1.45)
        curve.lineTo(4, -1.75)
        painter.drawPath(curve)


class DisclosureButton(QPushButton):
    def __init__(self, text, parent=None):
        super().__init__(text, parent)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setProperty("kind", "foldNav")
        self.setIcon(icon("layers", "#576887", 17))

    def paintEvent(self, event):
        super().paintEvent(event)
        _paint_chevron(self, 0 if self.isChecked() else -90)

    def keyPressEvent(self, event):
        if event.modifiers() == Qt.NoModifier and event.key() in (Qt.Key_Left, Qt.Key_Right):
            self.setChecked(event.key() == Qt.Key_Right)
            event.accept()
        else:
            super().keyPressEvent(event)


class Choice(QComboBox):
    """Custom indicator with a native accessible combo and keyboard navigation."""
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setView(QListView())
        self.setMaxVisibleItems(10)
        self.setMinimumHeight(36)
        self.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(6)

    def showPopup(self):
        self.view().setMinimumWidth(min(410,max(self.width(),self.view().sizeHintForColumn(0)+40)))
        super().showPopup()
        self.update()

    def hidePopup(self):
        super().hidePopup()
        self.update()

    def wheelEvent(self,event):
        if self.view().isVisible():super().wheelEvent(event)
        else:event.ignore()

    def paintEvent(self,event):
        super().paintEvent(event)
        _paint_chevron(self, 180 if self.view().isVisible() else 0)


class CalendarDateTimeEdit(QDateTimeEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCalendarPopup(True)
        self.setStyleSheet("QDateTimeEdit::drop-down {border:0;width:26px;}")

    def paintEvent(self, event):
        super().paintEvent(event)
        _paint_chevron(self, 180 if self.calendarWidget().isVisible() else 0)


class Toggle(QCheckBox):
    def __init__(self,description):
        super().__init__(description)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(42,26)
        self.setAccessibleName(description)

    def hitButton(self,pos):
        return self.rect().contains(pos)

    def paintEvent(self,event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            if self.hasFocus():
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor("#6176bd"),1.5));p.drawRoundedRect(QRectF(1,1,40,24),12,12)
            color=("#5165b9" if self.isChecked() else "#bac3d6") if self.isEnabled() else "#dbe0eb"
            edge=("#3951af" if self.isChecked() else "#99a8c4") if self.isEnabled() else "#c9d1e2"
            shade = 118 if self.isDown() else 109 if self.underMouse() and self.isEnabled() else 100
            p.setPen(QPen(QColor(edge).darker(shade), 1))
            p.setBrush(QColor(color).darker(shade))
            p.drawRoundedRect(QRectF(2.5,2.5,37,21),10.5,10.5)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("white"));p.drawEllipse(QPointF(29 if self.isChecked() else 13,13),8,8)


def search_box():
    edit=QLineEdit()
    edit.addAction(icon("search","#7587ad",17),QLineEdit.LeadingPosition)
    edit.setClearButtonEnabled(True)
    return edit


def button(s,kind="secondary",fn=None,ic=None):
    w=QPushButton(s);w.setProperty("kind",kind);w.setCursor(Qt.PointingHandCursor)
    if ic:
        w.setIcon(icon(ic,"#ffffff" if kind=="primary" else "#576887",17))
        w.setProperty("glyph",ic)
    if fn:w.clicked.connect(fn)
    return w


def card(spacing=12):
    w=QFrame();w.setObjectName("card")
    b=QVBoxLayout(w);b.setContentsMargins(21,17,21,17);b.setSpacing(spacing)
    return w,b


def row(*items):
    l=QHBoxLayout();l.setSpacing(10)
    for w in items:
        if w is None:l.addStretch()
        elif isinstance(w,int):l.addSpacing(w)
        else:l.addWidget(w)
    return l


CSS="""
* {font-size:14px;color:#25304a;}
QWidget#window, QScrollArea, QWidget#page {background:#f5f7fc;}
QWidget#page {background:qlineargradient(x1:0,y1:0,x2:0.8,y2:0.62,stop:0 #eef0fe,stop:0.56 #f5f7fc,stop:1 #f3f8fa);}
QFrame#side {background:qlineargradient(x1:0,y1:0,x2:0.66,y2:1,stop:0 #fdfdff,stop:0.5 #f6f7ff,stop:1 #eef2fb);
    border:0;border-right:1px solid #dfe4ef;}
QFrame#card,QFrame#list,QFrame#inlineTools {
    background:#ffffff;
    border:1px solid #dfe5ef;border-radius:16px;}
QComboBox#accountPicker {background:#fff;color:#273d67;font-weight:550;border-radius:10px;}
QComboBox#interfaceFont {min-width:96px;}
QLabel#homeExitIP {color:#1e4872;font-weight:650;font-size:18px;}
QFrame#inlineHost {background:white;border:1px solid #dbe1ee;}
QLabel {background:transparent;}
QLabel[kind="brand"] {font-size:17px;font-weight:700;color:#212547;}
QLabel[kind="title"] {font-size:25px;font-weight:700;color:#192442;}
QLabel[kind="hero"] {font-size:28px;font-weight:700;color:white;}
QLabel[kind="metric"] {font-size:27px;font-weight:650;color:#1c3056;}
QLabel[kind="section"] {font-size:16px;font-weight:650;color:#232f4d;}
QLabel[kind="sub"],QLabel[kind="eyebrow"],QLabel[kind="brandSub"] {font-size:13px;color:#58667f;}
QLabel[kind="flag"] {color:#126b5b;background:#def5ed;border-radius:10px;padding:3px 9px;font-size:12px;font-weight:600;}
QLabel[kind="muted"] {font-size:13px;color:#697690;}
QLabel[kind="value"] {font-size:15px;font-weight:600;color:#27344b;}

QPushButton {min-height:32px;padding:1px 13px;background:#ffffff;border:1px solid #cdd8eb;
    border-radius:10px;font-weight:500;font-size:14px;color:#394866;}
QPushButton:enabled:hover {background:#f2f5ff;border-color:#a6b6df;color:#354997;}
QPushButton:enabled:checked {background:#e7ecff;border-color:#aebff4;color:#334bba;}
QPushButton:enabled:pressed {background:#dce5fa;border-color:#97aadb;}
QPushButton:enabled:focus {border-color:#526bc5;}
QPushButton[kind="primary"] {background:qlineargradient(x1:0,y1:0,x2:1,y2:0.4,stop:0 #4859d6,stop:1 #6354cf);
    color:white;border-color:#414cc0;padding:2px 14px;font-weight:600;}
QPushButton[kind="primary"]:enabled:hover {background:#394fc5;border-color:#3046b2;color:white;}
QPushButton[kind="primary"]:enabled:pressed {background:#32418c;border-color:#283a8c;color:white;}
QPushButton[kind="primary"]:enabled:focus {border-color:#182e85;}
QPushButton[kind="quiet"] {background:#fafbfe;color:#465574;border-color:#dce2ed;
    border-radius:8px;padding:0px 8px;min-height:28px;font-size:13px;}
QPushButton[kind="quiet"]:enabled:hover {background:#f1f1ff;border-color:#adb4eb;color:#3e42a4;}
QPushButton[kind="quiet"]:enabled:pressed {background:#e2e6ff;border-color:#919fe5;}
QPushButton[kind="quiet"]:enabled:focus {border-color:#5b62cd;}

QFrame#side QPushButton {text-align:left;padding:3px 11px;background:rgba(255,255,255,165);border:1px solid #e3e7f1;
    border-radius:12px;color:#3e4964;font-size:15px;font-weight:500;min-height:38px;}
QFrame#side QPushButton[networkChild="true"] {padding:1px 5px 1px 26px;font-size:13px;color:#536178;}
QFrame#side QPushButton:enabled:hover {background:#e8edfc;border-color:#b4c2e5;}
QFrame#side QPushButton:enabled:checked {
    background:qlineargradient(x1:0,y1:0,x2:1,y2:0.45,stop:0 #4854c4,stop:1 #6252ce);
    border-color:#454abe;color:#ffffff;font-weight:600;}
QFrame#side QPushButton:enabled:checked:hover:!pressed {background:#424db9;}
QFrame#side QPushButton:enabled:pressed {background:#dce1fb;border-color:#9dabd5;}
QFrame#side QPushButton:enabled:checked:pressed {background:#363f9f;border-color:#303882;}
QFrame#side QPushButton:enabled:focus {border-color:#526bc5;}
QScrollArea#sidebarScroll,QWidget#sidebarEntries {background:transparent;border:0;}
QFrame#side QPushButton[serviceShortcut="true"] {min-height:30px;padding:2px 12px;}

QFrame#targets {background:#ffffff;border:1px solid #d9e1f1;border-radius:13px;}
QPushButton[kind="target"] {background:#fbfcff;border-color:#d6e0f0;color:#56627b;
    padding:1px 6px;min-height:31px;}
QPushButton[kind="target"]:hover {background:#f0f3fc;}
QPushButton[kind="target"]:checked {background:#e9eeff;color:#324bc1;border-color:#ccd8ff;font-weight:650;}
QPushButton[kind="target"]:focus {border-color:#899bd3;}
QPushButton[kind="target"]:enabled:pressed {background:#dbe3f7;border-color:#9dadcf;}
QPushButton[kind="launch"] {background:#fff;color:#2c395b;padding:2px 17px;border:1px solid #cad6f0;
    font-weight:650;border-radius:8px;min-height:34px;}
QPushButton[kind="launch"]:hover {background:#edf1ff;}
QPushButton[kind="launch"]:pressed {background:#dce4fb;}
QPushButton[kind="webAlt"] {background:rgba(235,243,255,38);color:white;border:1px solid rgba(229,240,255,105);
    padding:2px 16px;font-weight:600;min-height:34px;}
QPushButton[kind="webAlt"]:hover {background:rgba(235,243,255,63);color:white;}
QPushButton[kind="webAlt"]:pressed {background:#303d62;}
QPushButton[kind="webAlt"]:focus {border-color:white;}

QLineEdit,QComboBox,QSpinBox,QPlainTextEdit,QListWidget,QDateTimeEdit {
    border:1px solid #d8deec;border-radius:10px;background:#fcfdff;padding:6px 10px;
    selection-background-color:#d6dffa;selection-color:#293d83;}
QComboBox {min-height:22px;padding-right:6px;font-size:14px;}
QComboBox::drop-down {border:0;width:26px;subcontrol-origin:padding;subcontrol-position:center right;}
QComboBox QAbstractItemView {background:#fff;selection-background-color:#e6ebfc;
    color:#313e58;selection-color:#344b9e;border:1px solid #d6deec;outline:none;padding:5px;}
QComboBox QAbstractItemView::item {min-height:30px;padding:2px 9px;border-radius:5px;}
QComboBox QAbstractItemView::item:hover {background:#f0f3fb;}
QComboBox QAbstractItemView::item:selected {background:#e7ecfc;color:#344ba3;}
QComboBox:hover,QLineEdit:hover,QSpinBox:hover,QDateTimeEdit:hover {border-color:#a8b3d0;}
QLineEdit:focus,QComboBox:focus,QSpinBox:focus,QPlainTextEdit:focus,QDateTimeEdit:focus {border-color:#6880e7;background:#fff;}
QLineEdit:disabled,QComboBox:disabled,QSpinBox:disabled,QDateTimeEdit:disabled {background:#f1f3f7;color:#9098a6;}
QLineEdit,QSpinBox,QDateTimeEdit {min-height:21px;font-size:14px;}
QTabWidget::pane {border:0;}
QToolTip {background:#28334d;color:white;border:1px solid #28334d;border-radius:4px;padding:5px;}
QScrollArea {border:0;}
QDialog,QMessageBox {background:#f4f6fb;}
QTableWidget {background:white;alternate-background-color:#f7f9fd;gridline-color:#eef1f8;
    selection-background-color:#e7ecfb;selection-color:#364c96;border:0;outline:0;}
QTableWidget::item {padding:0px 6px;border:none;}
QTableWidget::item:hover:!selected {background:#f1f4fb;}
QTableWidget::item:selected {background:#e6ebfb;color:#344895;}
QHeaderView::section {background:#eef3fb;color:#415679;border:none;padding:9px 6px;font-size:13px;font-weight:600;}
QMenu {background:white;padding:6px;border:1px solid #d8dfed;border-radius:10px;}
QMenu::item {padding:8px 16px;border-radius:7px;}
QMenu::item:selected {background:#eaf0fc;color:#354b9d;}
QMenu::separator {height:1px;background:#e6eaf3;margin:4px;}
QScrollBar:vertical {border:none;background:transparent;width:9px;margin:0;}
QScrollBar::handle:vertical {background:#cdd3e4;min-height:30px;border-radius:3px;margin:1px;}
QScrollBar::handle:vertical:hover {background:#a4b0ca;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:transparent;}
"""

CSS += """
QPushButton[kind="tool"] {background:#fff; min-height:32px; padding:0px 6px; border-color:#d5dce9;}
QPushButton[kind="tool"]:enabled:checked:hover:!pressed {background:#d9e3ff;}
QFrame#serviceCard {background:#fff; border:1px solid #dfe6f2;border-radius:15px;}
QFrame#serviceCard[current="true"] {border:1px solid #a3b3fa;background:#fcfdff;}
QPushButton[kind="serviceTitle"] {padding:0 8px; border-radius:9px; border-color:#d4deef;
    background:#fbfcff; font-size:16px;font-weight:650;color:#192944;}
QPushButton[kind="serviceTitle"]:enabled:checked:hover:!pressed {background:#d9e3ff;}
QPushButton[kind="openService"] {min-height:32px; padding:0px; border-color:#c8d6f7;background:#eaf0ff;}
QPushButton[kind="openService"][current="true"] {color:white; background:#465eda;border-color:#384fca;}
QPushButton[kind="openService"][current="true"]:hover {background:#354bc1;color:white;}
QPushButton[kind="openService"][current="true"]:pressed {background:#32418c;}
QPushButton[kind="openService"][current="true"]:focus {border-color:#182e85;}
QFrame#serviceCard QComboBox {background:#f5f7fc;border:1px solid #edf0f7;color:#374568;padding-left:8px;}
QFrame#serviceCard QComboBox:hover, QFrame#serviceCard QComboBox:focus {border-color:#9baef2;background:#fff;}

QPushButton:disabled,QPushButton[kind]:disabled,QFrame#side QPushButton:disabled,
QPushButton[kind="openService"][current="true"]:disabled {
    background:#f1f3f8;color:#818da3;border-color:#dce2ed;}
QPushButton[kind="webAlt"]:disabled,QPushButton[kind="launch"]:disabled {
    background:#424c68;color:#bfc5d6;border-color:#667392;}
"""
