"""Shared layout for the manager's local configuration dialogs."""
from html import escape
from PySide6.QtCore import QEvent, QObject, Qt, QSize
from PySide6.QtWidgets import QCheckBox, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout

from .theme import button, icon_label, label


STYLE = """
QDialog#managerDialog {background:qlineargradient(x1:0,y1:0,x2:1,y2:0.65,
    stop:0 #eff0ff,stop:0.55 #f7f8fc,stop:1 #eff9f8);}
QLabel#dialogIcon {border-radius:12px;background:#e3e6ff;border:1px solid #d6dbfc;}
QLabel#dialogHeading {font-size:21px;font-weight:700;color:#22274a;background:transparent;}
QLabel#dialogOwner {color:#536483;background:transparent;}
QFrame#dialogSurface {background:#ffffff;border:1px solid #dfe4f0;border-radius:17px;}
QFrame#dialogSurface QLabel {background:transparent;color:#39455e;}
QLabel#dialogError {border:1px solid #ebccc7;border-radius:7px;background:#fff2ef;color:#913b30;padding:7px 10px;}
QScrollArea#dialogScroll,QScrollArea#dialogScroll > QWidget {background:transparent;border:0;}
QFrame#dialogRule {background:#e5e9f0;max-height:1px;border:0;}
QFrame#dialogSurface QLabel#dialogSubhead {font-weight:600;color:#35476d;}
QFrame#dialogSurface QLabel#dialogHint {color:#586780;}
QDialog#managerDialog QPushButton:default:enabled {border-color:#354bc0;}
QDialog#managerDialog QPushButton:default:enabled:focus {border-color:#182e85;}
QCheckBox {spacing:6px; padding:4px 6px; border:1px solid #d6e0f1; border-radius:7px; background:#fbfcff;}
QCheckBox:hover {background:#f0f4ff; border-color:#afbee6;}
QCheckBox:checked {background:#edf2ff; border-color:#b7c7f0;}
QCheckBox:pressed {background:#dce6ff;}
QCheckBox:focus {border-color:#526bc5;}
QCheckBox:disabled {background:#f4f6fa; color:#8490a7; border-color:#dfe5ef;}
QCalendarWidget QWidget#qt_calendar_navigationbar {background:#eef2fb; padding:3px;}
QCalendarWidget QToolButton {background:white; color:#314165; border:1px solid #cbd7ed;
    border-radius:6px; padding:3px 5px; margin:2px;}
QCalendarWidget QToolButton:hover {background:#e5edff; border-color:#a7bae8;}
QCalendarWidget QToolButton:pressed {background:#d6e1ff;}
QCalendarWidget QToolButton:focus {border-color:#526bc5;}
QCalendarWidget QToolButton:disabled {background:#f4f6fa; color:#8490a7; border-color:#dfe5ef;}
QDialog#managerDialog QLineEdit:focus, QDialog#managerDialog QComboBox:focus,
QDialog#managerDialog QDateTimeEdit:focus {background:white;border-color:#607ae7;}
"""


class _Scroll(QScrollArea):
    def sizeHint(self):
        contents = self.widget()
        if contents is None:
            return super().sizeHint()
        natural = contents.sizeHint()
        # Keep the actions visible even on a low-resolution laptop. Only the
        # fields scroll, and changing route may shorten the natural height.
        screen = self.screen()
        height = max(170, screen.availableGeometry().height() - 230) if screen else 510
        return QSize(natural.width() + 14, min(natural.height() + 2, height))


class _Owner(QLabel):
    def __init__(self, name):
        super().__init__()
        self.name = name
        self.setTextFormat(Qt.PlainText)
        self.setText(name)
        self.setAccessibleName(name)
        self.setObjectName("dialogOwner")
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        display = self.fontMetrics().elidedText(self.name, Qt.ElideMiddle, self.contentsRect().width())
        self.setText(display)
        self.setToolTip(("<qt>" + escape(self.name) + "</qt>") if display != self.name else "")


class _ActionKeys(QObject):
    """Consume Enter before Qt can send it to an unrelated default action."""
    def eventFilter(self, watched, event):
        if event.type() != QEvent.KeyPress or event.key() not in (Qt.Key_Return, Qt.Key_Enter):
            return False
        event.accept()
        # Checkboxes use Space. Enter on the direct-download option cannot submit.
        if (isinstance(watched, QPushButton) and watched.isEnabled() and watched.isVisible()
                and not event.isAutoRepeat() and event.modifiers() in (Qt.NoModifier, Qt.KeypadModifier)):
            watched.click()
        return True


class DialogShell:
    def __init__(self, dialog, title, glyph, *, width=550):
        dialog.setObjectName("managerDialog")
        dialog.setWindowTitle(title)
        dialog.setStyleSheet(STYLE)
        dialog.setMinimumWidth(min(width, max(320, dialog.screen().availableGeometry().width() - 40)))
        outer = self.outer = QVBoxLayout(dialog)
        outer.setContentsMargins(22, 20, 22, 18)
        outer.setSpacing(15)
        head = QHBoxLayout()
        head.setSpacing(12)
        mark = icon_label(glyph, "#4656b7", 22)
        mark.setObjectName("dialogIcon")
        mark.setFixedSize(39, 39)
        mark.setAlignment(Qt.AlignCenter)
        head.addWidget(mark, 0, Qt.AlignTop)
        self.headings = QVBoxLayout()
        self.headings.setSpacing(3)
        heading = label(title)
        heading.setObjectName("dialogHeading")
        self.headings.addWidget(heading)
        head.addLayout(self.headings, 1)
        outer.addLayout(head)

        self.scroll = _Scroll()
        self.scroll.setObjectName("dialogScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setFocusPolicy(Qt.NoFocus)
        self.surface = QFrame()
        self.surface.setObjectName("dialogSurface")
        self.fields = QVBoxLayout(self.surface)
        self.fields.setContentsMargins(16, 16, 16, 16)
        self.fields.setSpacing(11)
        self.scroll.setWidget(self.surface)
        outer.addWidget(self.scroll, 1)
        self.error = label("", "sub")
        self.error.setObjectName("dialogError")
        self.error.setTextFormat(Qt.PlainText)
        self.error.setWordWrap(True)
        self.error.hide()
        outer.addWidget(self.error)

    def add_owner(self, account_name):
        self.headings.addWidget(_Owner(account_name))

    def actions(self, dialog, caption):
        footer = QHBoxLayout()
        footer.setSpacing(9)
        footer.addStretch()
        cancel = button("取消", fn=dialog.reject)
        confirm = button(caption, "primary", dialog.submit)
        cancel.setMinimumSize(72, 35)
        confirm.setMinimumSize(94, 35)
        footer.addWidget(cancel)
        footer.addWidget(confirm)
        self.outer.addLayout(footer)
        self.keys = _ActionKeys(dialog)
        for action in dialog.findChildren(QPushButton):
            action.setAutoDefault(False)
            action.installEventFilter(self.keys)
        for option in dialog.findChildren(QCheckBox):
            option.installEventFilter(self.keys)
        confirm.setDefault(True)


def form_section(text):
    """A short section title separates the route fields from the account."""
    wrapper = QFrame()
    inner = QHBoxLayout(wrapper)
    inner.setContentsMargins(0, 5, 0, 0)
    inner.setSpacing(10)
    title = label(text)
    title.setObjectName("dialogSubhead")
    inner.addWidget(title)
    rule = QFrame()
    rule.setObjectName("dialogRule")
    rule.setFixedHeight(1)
    inner.addWidget(rule, 1)
    return wrapper
