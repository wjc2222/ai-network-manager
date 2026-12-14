"""Shared layout for the manager's local configuration dialogs."""
from html import escape
from PySide6.QtCore import Qt, QSize
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout

from .theme import button, icon_label, label


STYLE = """
QDialog#managerDialog {background:#f3f5fa;}
QLabel#dialogIcon {border-radius:11px;background:#e6ebfb;border:1px solid #dfe5f7;}
QLabel#dialogHeading {font-size:21px;font-weight:700;color:#182b51;background:transparent;}
QLabel#dialogOwner {color:#536483;background:transparent;}
QFrame#dialogSurface {background:#ffffff;border:1px solid #dfe6f2;border-radius:16px;}
QFrame#dialogSurface QLabel {background:transparent;color:#39455e;}
QLabel#dialogError {border:1px solid #ebccc7;border-radius:7px;background:#fff2ef;color:#913b30;padding:7px 10px;}
QScrollArea#dialogScroll,QScrollArea#dialogScroll > QWidget {background:transparent;border:0;}
QFrame#dialogRule {background:#e5e9f0;max-height:1px;border:0;}
QFrame#dialogSurface QLabel#dialogSubhead {font-weight:600;color:#35476d;}
QFrame#dialogSurface QLabel#dialogHint {color:#586780;}
QDialog#managerDialog QPushButton:default {border-color:#4758ba;}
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
        for auxiliary in dialog.findChildren(QPushButton):
            auxiliary.setAutoDefault(False)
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
