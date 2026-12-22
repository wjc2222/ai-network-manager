"""Create a desktop shortcut without replacing an existing file."""
import os
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QFile, QFileInfo, QStandardPaths

from . import APP_NAME, APP_STEM, INSTALLER_KEY


def launcher():
    exe = Path(sys.executable)
    if sys.platform == "darwin" and getattr(sys, "frozen", False):
        if exe.parent.parts[-2:] == ("Contents", "MacOS") and exe.parents[2].suffix == ".app":
            return exe.parents[2]
    if (os.name == "nt" and getattr(sys, "frozen", False)
            and exe.name.casefold() == (APP_STEM + ".exe").casefold() and exe.is_file()):
        return exe
    return None


def _installed(exe):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, INSTALLER_KEY) as key:
            root, _ = winreg.QueryValueEx(key, "InstallDir")
            return isinstance(root, str) and Path(root) == exe.parent
    except OSError:
        return False


def desktop_shortcut(exe, directory=None):
    destination = directory or QStandardPaths.writableLocation(QStandardPaths.DesktopLocation)
    if not destination or not Path(destination).is_dir():
        raise OSError("桌面目录不可用")
    exe = Path(exe).resolve(strict=True)
    if sys.platform == "darwin":
        if exe.suffix != ".app" or not (exe / "Contents/MacOS" / APP_STEM).is_file():
            raise OSError("未找到主程序")
        link = Path(destination) / (APP_NAME + ".app")
        try:
            link.symlink_to(exe, target_is_directory=True)
        except FileExistsError:
            if link.is_symlink() and link.resolve() == exe:
                return link, False
            raise
        return link, True
    if os.name != "nt":
        raise OSError("桌面目录不可用")
    if exe.name.casefold() != (APP_STEM + ".exe").casefold() or not exe.is_file():
        raise OSError("未找到主程序")
    # MSI owns the unsuffixed shortcut. Uninstalling it must not remove a portable one.
    name = APP_NAME if _installed(exe) else APP_NAME + "（便携版）"
    link = Path(destination) / (name + ".lnk")
    if os.path.lexists(link):
        if not link.is_symlink() and Path(QFileInfo(str(link)).symLinkTarget()) == exe:
            return link, False
        raise FileExistsError("桌面已有同名文件")
    # Windows rename refuses an existing destination even if it appeared after our check.
    with tempfile.TemporaryDirectory(dir=destination, prefix=".ainet-") as tmp:
        candidate = Path(tmp) / link.name
        if not QFile.link(str(exe), str(candidate)) or Path(QFileInfo(str(candidate)).symLinkTarget()) != exe:
            raise OSError("创建快捷方式失败")
        candidate.rename(link)
    return link, True
