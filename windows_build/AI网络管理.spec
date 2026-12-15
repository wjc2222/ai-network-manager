# -*- mode: python ; coding: utf-8 -*-
import os
from pathlib import Path

root = Path(SPECPATH).parent
work = Path(os.environ.get("AINET_BUILD") or os.environ["CLAUDENET_BUILD"])
name = "AI网络管理"
a = Analysis(
    [str(root / "main.py")],
    pathex=[str(root)],
    # Web checks run in a separate invocation of this same executable. Explicit
    # imports keep their Qt helper/resources even when imports move into slots.
    binaries=[],
    datas=[(str(root / "claude_net" / "guide_images" / "*.png"), "claude_net/guide_images")],
    hiddenimports=[
        # win32file.GetFileInformationByHandle constructs timezone-aware timestamps.
        "win32timezone",
        "claude_net.webcheck", "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets", "PySide6.QtPrintSupport",
    ], hookspath=[], runtime_hooks=[],
    excludes=["tkinter","matplotlib","numpy","pandas","PyQt5","PyQt6","IPython",
              "PIL","scipy","setuptools","torch","cryptography",
              "PySide2","PySide6.QtWebEngineQuick","PySide6.QtWebView",
              "PySide6.QtMultimedia","PySide6.QtMultimediaWidgets"],
    noarchive=False, optimize=0,
)


def used(item):
    rel = item[0].replace("\\", "/").lower()
    if rel.endswith((".ttf", ".ttc", ".otf", ".woff", ".woff2")):
        return False
    if not rel.startswith("pyside6/"):
        return True
    leaf = rel.rsplit("/", 1)[-1]
    if ".debug." in leaf or "/qml/" in rel:
        # The program uses QWebEngineView (Widgets), not imported QML files.
        # Native Qt Quick/QML DLLs are still dependencies of QtWebEngineCore.
        return False
    if "/translations/qtwebengine_locales/" in rel:
        return leaf.endswith(".pak")
    if "/translations/" in rel:
        return leaf in {"qtbase_zh_cn.qm", "qtbase_zh_tw.qm", "qtwebengine_zh_cn.qm",
                        "qtwebengine_zh_tw.qm"}
    if "/plugins/" in rel:
        return leaf in {"qwindows.dll", "qoffscreen.dll", "qminimal.dll", "qmodernwindowsstyle.dll",
                        "qico.dll", "qsvg.dll", "qsvgicon.dll", "qnetworklistmanager.dll",
                        "qgif.dll", "qjpeg.dll", "windowsprintersupport.dll",
                        "qcertonlybackend.dll", "qopensslbackend.dll", "qschannelbackend.dll"}
    if leaf.startswith("qt6") and leaf.endswith(".dll"):
        # Also checked transitively from the shipped PE import tables at finish.
        return leaf in {
            "qt6core.dll", "qt6gui.dll", "qt6network.dll", "qt6widgets.dll", "qt6svg.dll",
            "qt6webenginewidgets.dll", "qt6webenginecore.dll", "qt6webchannel.dll",
            "qt6printsupport.dll", "qt6positioning.dll", "qt6opengl.dll", "qt6quick.dll",
            "qt6quickwidgets.dll", "qt6qml.dll", "qt6qmlmeta.dll", "qt6qmlmodels.dll",
            "qt6qmlworkerscript.dll",
        }
    # Mesa's optional software OpenGL distribution is not a WebEngine dependency.
    return leaf != "opengl32sw.dll"


pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name=name,
          debug=False, strip=False, upx=False, console=False,
          disable_windowed_traceback=True,
          version=str(work / "version.txt"), icon=[str(work / "brand.ico")])
coll = COLLECT(exe, [i for i in a.binaries if used(i)], [i for i in a.datas if used(i)],
               strip=False, upx=False, name=name)
