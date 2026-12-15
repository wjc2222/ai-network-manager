"""Local display preferences for an existing account."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QButtonGroup, QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton

from .dialog_shell import DialogShell, form_section
from .model import by_id
from .theme import label


_AVATARS = {
    "blue": ("靛蓝", "#374fc3", "#e8edff"),
    "jade": ("青绿", "#166555", "#dcf4eb"),
    "violet": ("紫罗兰", "#7345a4", "#f2e9ff"),
    "amber": ("琥珀", "#924d17", "#fff0d9"),
}


def account_note(account):
    text = account.get("note")
    return text.strip() if isinstance(text, str) else ""


def _initial(name):
    return (name.strip()[:1] or "•").upper()[:1]


def account_avatar(account, display_name):
    key = account.get("avatar")
    if not isinstance(key, str) or key not in _AVATARS:
        return None
    title, ink, tint = _AVATARS[key]
    mark = QLabel()
    mark.setObjectName("accountAvatar")
    mark.setTextFormat(Qt.PlainText)
    mark.setText(_initial(display_name))
    mark.setAccessibleName(title + "头像")
    mark.setStyleSheet(f"QLabel#accountAvatar {{color:{ink};background:{tint};"
                       "border-radius:10px;font-size:18px;font-weight:600;}")
    return mark


class AccountExtras(QDialog):
    def __init__(self, window, account, display_name):
        super().__init__(window)
        self.manager, self.owner = window, account["id"]
        self.shell = shell = DialogShell(self, "备注与头像", "user", width=460)
        shell.add_owner(display_name)
        shell.fields.addWidget(form_section("账号头像"))
        group = QButtonGroup(self)
        self.avatars = group
        options = QHBoxLayout()
        options.setSpacing(7)
        selected = account.get("avatar")
        for key, (title, ink, tint) in {"": ("应用图标", "#465eda", "#f2f4fa"), **_AVATARS}.items():
            caption = _initial(display_name).replace("&", "&&") if key else title
            option = QPushButton(caption)
            option.setProperty("avatar", key)
            option.setToolTip(title)
            option.setAccessibleName(title)
            option.setCursor(Qt.PointingHandCursor)
            option.setCheckable(True)
            option.setFixedSize(44 if key else 92, 42)
            option.setStyleSheet(
                f"QPushButton {{background:{tint}; color:{ink}; border-radius:10px;"
                "min-height:36px; padding:0; font-weight:600; border:1px solid #cbd6ec;}"
                "QPushButton:hover {border-color:#8ba0dd;}"
                "QPushButton:checked {border:2px solid #465eda;}"
                "QPushButton:pressed {background:#dae4ff;}"
                "QPushButton:focus {border-color:#223c9a;}"
                "QPushButton:disabled {background:#f1f3f8; color:#818da3; border-color:#dce2ed;}")
            group.addButton(option)
            option.setChecked(not key or selected == key)
            options.addWidget(option)
        options.addStretch()
        shell.fields.addLayout(options)
        shell.fields.addWidget(form_section("账号备注"))
        self.note = QLineEdit()
        self.note.setObjectName("accountNoteInput")
        self.note.setAccessibleName("账号备注")
        self.note.setPlaceholderText("例如项目名称或用途，最多 120 字")
        self.note.setText(account_note(account))
        self.note.textChanged.connect(shell.error.hide)
        self.note.setClearButtonEnabled(True)
        if getattr(window, "discreet", False):
            self.note.setEchoMode(QLineEdit.Password)
        shell.fields.addWidget(self.note)
        hint = label("备注仅保存在本机。请勿填写密码、密钥等登录信息。", "sub")
        hint.setWordWrap(True)
        shell.fields.addWidget(hint)
        shell.actions(self, "保存")

    def submit(self):
        note = self.note.text().strip()
        if len(note) > 120 or any(ord(c) < 32 for c in note):
            self.shell.error.setText("备注请使用单行文字，最多 120 字。")
            self.shell.error.show()
            self.note.setFocus()
            return

        def apply(state):
            account = by_id(state["accounts"], self.owner)
            if not account:
                raise ValueError("账号已移除。")
            avatar = self.avatars.checkedButton().property("avatar")
            for key, value in (("avatar", avatar), ("note", note)):
                if value:
                    account[key] = value
                else:
                    account.pop(key, None)

        if self.manager.save(apply):
            self.accept()


def edit_extras(window, owner, display_name):
    account = by_id(window.state["accounts"], owner)
    if not account or window.closing:
        return
    dialog = AccountExtras(window, account, display_name)
    try:
        if dialog.exec() == QDialog.Accepted:
            window.draw()
    finally:
        dialog.deleteLater()
