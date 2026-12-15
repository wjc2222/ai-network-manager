"""Reproducible Windows build assets. Used only by build.ps1."""
from __future__ import annotations

from importlib import metadata
import hashlib
from pathlib import Path
import shutil
import struct
import sys
import ssl
import zlib
import zipfile

from claude_net import APP_NAME, APP_STEM, __version__
from claude_net.bundled_core import MIHOMO_SHA256, MIHOMO_VERSION


def verified_binary():
    core = Path(__file__).resolve().parent / "core" / "mihomo.exe"
    if not core.is_file() or core.resolve(strict=True) != core or digest(core).hex() != MIHOMO_SHA256:
        raise RuntimeError("Missing or unrecognized Mihomo. Run python -B scripts/prepare_core.py")
    return core


def check_frozen_core(dest: Path):
    # PyWin32 creates timezone-aware timestamps in native code, invisible to
    # import analysis. A source test cannot detect an incomplete frozen app.
    from PyInstaller.archive.readers import CArchiveReader
    reader = CArchiveReader(str(dest / f"{APP_STEM}.exe"))
    modules = reader.open_embedded_archive("PYZ.pyz").toc
    for name in ("claude_net.bundled_core", "win32timezone", "win32con", "pywintypes"):
        if name not in modules:
            raise RuntimeError(f"Missing frozen core dependency: {name}")
    if not (dest / "_internal" / "win32" / "win32file.pyd").is_file():
        raise RuntimeError("Missing win32file.pyd")


def check_environment():
    verified_binary()
    lock = Path(__file__).resolve().parent / "windows_build" / "requirements.lock"
    for line in lock.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, version = line.split("==")
        if metadata.version(name) != version:
            raise RuntimeError(f"Install windows_build/requirements.lock before building ({name})")


def digest(path: Path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def check_webengine(dest: Path):
    """Check the onedir layout against the installed wheel, including native imports."""
    import pefile
    source = Path(metadata.distribution("PySide6_Addons").locate_file("PySide6"))
    qt = dest / "_internal" / "PySide6"
    locales = "translations/qtwebengine_locales"
    resources = [
        "QtWebEngineProcess.exe", "QtWebEngineWidgets.pyd", "QtWebEngineCore.pyd",
        "Qt6WebEngineCore.dll", "Qt6WebEngineWidgets.dll",
        "resources/icudtl.dat", "resources/v8_context_snapshot.bin",
        "resources/qtwebengine_resources.pak", "resources/qtwebengine_resources_100p.pak",
        "resources/qtwebengine_resources_200p.pak", "resources/qtwebengine_devtools_resources.pak",
    ]
    packs = {p.name for p in (source / locales).glob("*.pak") if ".debug." not in p.name}
    if not {"en-US.pak", "zh-CN.pak", "zh-TW.pak"} <= packs:
        raise RuntimeError("Missing mandatory WebEngine locale packs in the build environment")
    for rel in resources + [f"{locales}/{name}" for name in sorted(packs)]:
        if not (qt / rel).is_file() or digest(qt / rel) != digest(source / rel):
            raise RuntimeError(f"Incomplete or modified WebEngine resource: {rel}")
    if "Prefix=." not in (qt / "qt.conf").read_text(encoding="utf-8").replace(" ", ""):
        raise RuntimeError("QtWebEngineProcess needs its own relocatable qt.conf")
    if any(".debug." in f.name.lower() for f in qt.rglob("*")):
        raise RuntimeError("Unexpected debug resource in release")
    available = {f.name.casefold() for f in qt.glob("*.dll")}
    wheel = {f.name.casefold() for f in source.glob("*.dll")}
    dirs = [pefile.DIRECTORY_ENTRY[k] for k in ("IMAGE_DIRECTORY_ENTRY_IMPORT",
                                              "IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT")]
    for path in qt.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in {".dll", ".pyd", ".exe"}:
            continue
        with pefile.PE(str(path), fast_load=True) as pe:
            pe.parse_data_directories(directories=dirs)
            for attr in ("DIRECTORY_ENTRY_IMPORT", "DIRECTORY_ENTRY_DELAY_IMPORT"):
                for entry in getattr(pe, attr, []):
                    lib = entry.dll.decode("ascii").casefold()
                    if lib in wheel and lib not in available:
                        raise RuntimeError(f"Missing local dependency {lib} required by {path.name}")
    print(f"Qt WebEngine verified, {len(packs)} locale packs and {len(available)} native DLLs")


def archive(folder: Path, target: Path):
    if folder.name != APP_STEM or not (folder / f"{APP_STEM}.exe").is_file():
        raise RuntimeError("Not a release directory")
    files = {p.relative_to(folder.parent).as_posix(): p for p in sorted(folder.rglob("*")) if p.is_file()}
    with zipfile.ZipFile(target, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as output:
        for name, path in files.items():
            output.write(path, name)
    with zipfile.ZipFile(target, "r") as check:
        if check.namelist() != list(files):
            raise RuntimeError("Unexpected release archive manifest")
        for name, path in files.items():
            with check.open(name) as stream:
                if hashlib.file_digest(stream, "sha256").digest() != digest(path):
                    raise RuntimeError(f"Archive validation failed for {name}")
    print(f"Verified all {len(files)} archived files by SHA-256")


def icon(work: Path):
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtWidgets import QApplication
    from claude_net.branding import ICON_SIZES, artwork

    app = QApplication.instance() or QApplication(["build-icon", "-platform", "offscreen"])
    sizes = ICON_SIZES
    offset = 6 + 16 * len(sizes)
    table = bytearray(struct.pack("<HHH", 0, 1, len(sizes)))
    payload = bytearray()
    for size in sizes:
        pix = artwork(size)
        assert not pix.isNull() and pix.width() == pix.height() == size
        buffer = QBuffer()
        buffer.open(QIODevice.WriteOnly)
        if not pix.save(buffer, "PNG"):
            raise RuntimeError("Could not render application icon")
        data = bytes(buffer.data())
        table += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset)
        payload += data
        offset += len(data)
    (work / "brand.ico").write_bytes(table + payload)
    version = (*map(int, __version__.split(".")), 0)
    (work / "version.txt").write_text(f"""VSVersionInfo(
      ffi=FixedFileInfo(filevers={version!r}, prodvers={version!r}, mask=0x3f, flags=0,
      OS=0x40004, fileType=1, subtype=0, date=(0, 0)),
      kids=[StringFileInfo([StringTable('080404B0', [
        StringStruct('FileDescription', '{APP_NAME}'),
        StringStruct('FileVersion', '{__version__}'),
        StringStruct('InternalName', '{APP_STEM}'),
        StringStruct('ProductName', '{APP_NAME}'),
        StringStruct('ProductVersion', '{__version__}'),
        StringStruct('OriginalFilename', '{APP_STEM}.exe')])]),
        VarFileInfo([VarStruct('Translation', [2052, 1200])])])""", encoding="utf-8")


def finish(dest: Path):
    source = Path(__file__).resolve().parent / "windows_build"
    if dest.name != APP_STEM or not (dest / f"{APP_STEM}.exe").is_file() or not (dest / "_internal").is_dir():
        raise RuntimeError("Missing PyInstaller onedir output")
    check_webengine(dest)
    check_frozen_core(dest)
    from claude_net.guide import TOPICS, IMAGE_DIR
    tutorial = dest / "_internal" / "claude_net" / "guide_images"
    images = {step.image + ".png" for topic in TOPICS.values() for step in topic.steps if step.image}
    if not images or {p.name for p in tutorial.glob("*.png")} != images:
        raise RuntimeError("Incomplete offline guide or unexpected screenshot")
    for filename in images:
        if digest(tutorial / filename) != digest(IMAGE_DIR / filename):
            raise RuntimeError("Offline screenshot mismatch: " + filename)
    # Never import the user's external installation, subscriptions or state.
    binary = dest / "core" / "mihomo.exe"
    binary.parent.mkdir()
    shutil.copyfile(verified_binary(), binary)
    if digest(binary).hex() != MIHOMO_SHA256:
        raise RuntimeError("Bundled Mihomo SHA-256 mismatch")
    # The independent-browser edition never distributes unpacked extensions.
    if any(dest.rglob("manifest.json")) or any(dest.rglob("*.crx")):
        raise RuntimeError("Unexpected browser extension in extension-free release")
    license_dir = dest / "licenses"
    shutil.copyfile(source.parent / "LICENSE", dest / "LICENSE")
    # Keep bundled licenses usable offline. Source-only links open file history for archived revisions.
    notices = (source.parent / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    notices = notices.replace("](windows_build/licenses/", "](licenses/")
    repository = "https://github.com/wjc2222/ai-network-manager/commits/main"
    for relative in ("windows_build/requirements.lock", "packaging_support.py", "docs/privacy.md"):
        notices = notices.replace(f"]({relative})", f"]({repository}/{relative})")
    (dest / "THIRD_PARTY_NOTICES.md").write_text(notices, encoding="utf-8")
    shutil.copytree(source / "licenses", license_dir, dirs_exist_ok=True)
    shutil.copyfile(source / "停止受管线路.cmd", dest / "停止受管线路.cmd")
    shutil.copyfile(Path(sys.base_prefix) / "LICENSE.txt", license_dir / "Python-LICENSE.txt")
    for name, suffix in (("PyYAML", "/licenses/license"), ("psutil", ".dist-info/license"),
                         ("pywin32", "win32/license.txt"), ("PyInstaller", "/licenses/copying.txt")):
        matches = [file for file in metadata.files(name)
                   if str(file).replace("\\", "/").lower().endswith(suffix)]
        if len(matches) != 1:
            raise RuntimeError(f"Unexpected {name} license layout")
        shutil.copyfile(matches[0].locate(), license_dir / f"{name}-LICENSE.txt")
    qt = metadata.version("PySide6_Essentials")
    if qt != "6.10.2":
        raise RuntimeError("Check and update the Qt notices before changing the pinned Qt release")
    text = f"""{APP_NAME} {__version__} · Windows x64
第三方软件说明

程序使用动态链接的 Qt {qt}、PySide6 Essentials 与 Addons {qt}、Shiboken6 {metadata.version('shiboken6')}。
© The Qt Company Ltd. 及各贡献者。采用 GNU LGPL 第 3 版许可。
许可全文见 licenses/LGPL-3.0-only.txt 与 licenses/GPL-3.0-only.txt。
Qt 所含第三方组件的通用声明见 licenses/Qt-third-party.txt，覆盖相关模块的多个平台。
内置网页检测使用 Qt WebEngine，其 Chromium、Qt Quick、QML 和定位模块所含第三方组件的
各自版权与许可声明见 licenses/Qt-WebEngine-third-party.txt。
Qt WebEngine 的第三方许可索引 https://doc.qt.io/qt-6.10/qtwebengine-licensing.html

这些库以可更换的 DLL 和扩展模块随附，未经本项目修改。允许依照相应许可修改、
重新链接和替换这些库，以及为调试上述修改而进行逆向工程。退出程序后，备份并
替换 _internal 下 PySide6 与 shiboken6 中的对应文件，保持 ABI、位数及相对目录一致。
相应版本的源代码可从以下地址获取。
Qt https://download.qt.io/archive/qt/6.10/{qt}/single/qt-everywhere-src-{qt}.tar.xz
PySide6 / Shiboken6 https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-{qt}-src/pyside-setup-everywhere-src-{qt}.tar.xz

其余随附组件的版权和条款见 licenses 目录。
CPython {sys.version.split()[0]}    Python-LICENSE.txt（含部分标准库依赖的声明）
PyYAML {metadata.version('PyYAML')}    PyYAML-LICENSE.txt
LibYAML 0.2.5    libyaml-LICENSE.txt
psutil {metadata.version('psutil')}    psutil-LICENSE.txt
pywin32 {metadata.version('pywin32')}    pywin32-LICENSE.txt
PyInstaller {metadata.version('PyInstaller')} 引导程序    PyInstaller-LICENSE.txt（含引导程序例外）
{ssl.OPENSSL_VERSION}    OpenSSL-LICENSE.txt（Apache License 2.0）
zlib {zlib.ZLIB_RUNTIME_VERSION}    zlib-LICENSE.txt
Microsoft C/C++ 与通用 C 运行库由 Microsoft 提供，适用相应的再发行条款。

内置 Mihomo {MIHOMO_VERSION}（Windows amd64 v2），来自 MetaCubeX/mihomo，作为独立进程运行。
保留上游可执行文件原始内容。版权归 Mihomo 及其贡献者。许可见 licenses/Mihomo-LICENSE.txt。
Go 和内核依赖的版权、许可与其他声明见 licenses/Mihomo-dependencies.txt。
SHA-256  {MIHOMO_SHA256}
对应源码与构建说明见 THIRD_PARTY_NOTICES.md 和本版本发布页。
https://github.com/wjc2222/ai-network-manager/releases/download/0.1.0/mihomo-{MIHOMO_VERSION}-source.zip
https://github.com/wjc2222/ai-network-manager/releases/download/0.1.0/mihomo-{MIHOMO_VERSION}-vendor.tar.gz

Clash Verge 为可选外部工具。受管 AI 桌面应用、Chrome 和 Edge 需按使用需求另行安装。
各产品名称及商标归其权利人所有。{APP_NAME} 是独立工具，与相关厂商无隶属关系。
"""
    (dest / "第三方许可说明.txt").write_text(text, encoding="utf-8-sig", newline="\r\n")
    forbidden = {".yaml", ".yml", ".db", ".dpapi", ".ttf", ".ttc", ".otf", ".woff", ".woff2",
                 ".sqlite", ".sqlite3", ".key", ".pem", ".pfx", ".dmp", ".log", ".har"}
    if any(f.is_file() and f.suffix.lower() in forbidden for f in dest.rglob("*")):
        raise RuntimeError("Unexpected settings, database or font file in the release")
    if not (license_dir / "Qt-third-party.txt").is_file() or not (
            license_dir / "Qt-WebEngine-third-party.txt").is_file():
        raise RuntimeError("Missing Qt third-party notices")
    if not all((license_dir / name).is_file() for name in ("Mihomo-LICENSE.txt", "Mihomo-dependencies.txt")):
        raise RuntimeError("Missing Mihomo license")
    if {p.relative_to(dest).as_posix() for p in dest.rglob("*.exe")} != {
        f"{APP_STEM}.exe", "core/mihomo.exe", "_internal/PySide6/QtWebEngineProcess.exe"
    }:
        raise RuntimeError("Unexpected executable in the release")


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "archive":
        archive(Path(sys.argv[2]), Path(sys.argv[3]))
    elif len(sys.argv) == 3 and sys.argv[1] == "finish":
        finish(Path(sys.argv[2]))
    else:
        check_environment()
        icon(Path(sys.argv[1]))
