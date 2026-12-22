"""A product label is not a launch identity: never attach to a shared Codex package."""
import sys

from PySide6.QtCore import Qt


def registered_packages():
    try:
        import winreg
        folder = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, folder, access=winreg.KEY_READ) as key:
            return tuple(winreg.EnumKey(key, i) for i in range(winreg.QueryInfoKey(key)[0]))
    except (ImportError, OSError):
        return ()


def desktop_reason():
    if sys.platform == "darwin":
        return "macOS 暂不支持受管 ChatGPT Desktop，请选 Chrome 或 Edge 网页入口。"
    ids = {package.split("_", 1)[0].casefold() for package in registered_packages()}
    if "openai.chatgpt-desktop" in ids or "openai.chatgpt" in ids:
        return "当前桌面版本尚未通过独立资料和线路验证，请选网页入口。"
    if "openai.codex" in ids:
        return "检测到 Codex 安装包，无法确认独立的 ChatGPT 受管入口。请选网页，无需重装。"
    return "未检测到兼容的独立桌面客户端。可直接使用 Chrome 或 Edge。"


def desktop_option(combo, *, compact=False):
    # Never create a selectable target until the native profile and proxy behavior
    # is verified. A previously selected gpt_app remains bound to its own Edge leaf.
    label = "Desktop · 暂不可用" if compact else "ChatGPT Desktop · 暂不可用"
    index = combo.count()
    combo.addItem(label, None)
    combo.setItemData(index, desktop_reason(), Qt.ToolTipRole)
    combo.model().item(index).setEnabled(False)


def unavailable(key):
    return sys.platform == "darwin" and key in ("desktop", "antigravity")


def add_target(combo, title, key):
    if unavailable(key):
        index = combo.count()
        combo.addItem(title + " · 暂不可用", None)
        combo.setItemData(index, "macOS 暂不支持此桌面端，请选择 Chrome 或 Edge 网页入口。", Qt.ToolTipRole)
        combo.model().item(index).setEnabled(False)
    else:
        combo.addItem(title, key)
