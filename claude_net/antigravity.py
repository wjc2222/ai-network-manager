"""Google Antigravity App for Windows. No IDE, URL or browser fallback.

The catalog was generated from official NSIS installers with valid Google LLC
Authenticode. The contained executables can be unsigned, as in version 2.36.0.
Trust the full manifest of the payload extracted from that signed release.
Never turn an EXE name, a registry value or unsigned version info into trust.
"""
from __future__ import annotations

from contextlib import ExitStack
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import stat

import psutil

from . import desktop


@dataclass(frozen=True)
class _Release:
    version: str
    files: int
    size: int
    payload: str
    uninstaller: str
    source: str
    installer_sha256: str


# Source: https://antigravity.google/releases/?tab=hub
# For each new build: verify the downloaded installer's Authenticode publisher
# and chain, then statically unpack $PLUGINSDIR/app-64.7z. Hash each regular
# file; sort by POSIX relative name, then SHA256 the concatenated name UTF-8,
# NUL and raw 32-byte file digests. The optional NSIS uninstaller is a sibling
# object $R0/Uninstall Antigravity.exe, outside the embedded app archive.
_RELEASES = (
    _Release("2.39.0", 455, 631134382,
             "4fb2c3d5fcbb46348a082ca8723abb26a134bc55f61d763cf0d30546d85e65c8",
             "01ac45ab0db97fe087e3a45a2c6246544f1a04feb162150ce8da6a8a81d5a713",
             "https://storage.googleapis.com/antigravity-public/antigravity-hub/"
             "2.39.0-6460267027103744/windows-x64/Antigravity-x64.exe",
             "1ec24fc86139629d4a678bc8c0ceb9948c2f8e5591694b3b02abfbac8ac9eb39"),
    _Release("2.36.0", 454, 621377630,
             "285cd4458aa6163a27b0e6d4b8f60697c3d30ac9ebfeda52999ec795c6590e0e",
             "763c113de780cc8232b0bafa45eaf70551d74fb24580f87730e05099624beb02",
             "https://storage.googleapis.com/antigravity-public/antigravity-hub/"
             "2.36.0-5596661662220288/windows-x64/Antigravity-x64.exe",
             "8ccd8a7a7239b779703f9c3a549a14f74ea62bf7ecf70f4f0e783397c32b4587"),
)
_EXE = "Antigravity.exe"
_UNINSTALL = "Uninstall Antigravity.exe"
_REGISTRATION = (r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
                 r"\121a0be4-63bd-531e-acf8-fc3924c7e984")


def _icon_path(value):
    if not isinstance(value, str):
        return None
    m = re.fullmatch(r'\s*(?:"([^"]+)"|([^",]+?))\s*(?:,\s*-?\d+)?\s*', value)
    if not m:
        return None
    path = Path(m[1] or m[2])
    return path if (path.is_absolute() and path.name.lower()==_EXE.lower()
                    and not path.drive.startswith("\\\\") and ".." not in path.parts) else None


def _candidates():
    import winreg
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive,_REGISTRATION,0,winreg.KEY_READ|view) as k:
                    path = _icon_path(winreg.QueryValueEx(k,"DisplayIcon")[0])
                    if path:
                        yield path
            except OSError:
                pass
    for var, folder in (("LOCALAPPDATA","Programs/Antigravity"),("LOCALAPPDATA","Google/Antigravity"),
                        ("ProgramFiles","Antigravity"),("ProgramFiles","Google/Antigravity")):
        if os.environ.get(var):
            yield Path(os.environ[var])/folder/_EXE


def _plain(info):
    return not stat.S_ISLNK(info.st_mode) and not getattr(info,"st_file_attributes",0)&1024


def _digest(path, expected):
    with path.open("rb") as stream:
        current = os.fstat(stream.fileno())
        if not os.path.samestat(current,expected) or current.st_size!=expected.st_size:
            raise ValueError
        h = hashlib.sha256()
        for block in iter(lambda:stream.read(1024*1024),b""):
            h.update(block)
        after = os.fstat(stream.fileno())
        if current.st_size!=after.st_size or current.st_mtime_ns!=after.st_mtime_ns:
            raise ValueError
        return h.digest()


def _release(exe, locks=None):
    """Return a signed-release match. Refuse redirects, additions and replacements."""
    if (not exe.is_absolute() or exe.drive.startswith("\\\\") or ".." in exe.parts
            or exe.name.lower()!=_EXE.lower() or any(not _plain(p.lstat()) for p in (exe,*exe.parents))
            or exe.resolve(strict=True)!=exe):
        raise ValueError
    base = exe.parent
    pending = [base]
    size = count = 0
    inventory = {}
    max_size = max(x.size for x in _RELEASES)
    max_files = max(x.files for x in _RELEASES)
    while pending:
        current = pending.pop()
        count += 1
        if count > max_files+16:
            raise ValueError
        with os.scandir(current) as entries:
            for entry in entries:
                p = Path(entry.path)
                info = p.lstat()
                if not _plain(info):
                    raise ValueError
                if stat.S_ISDIR(info.st_mode):
                    pending.append(p)
                    if len(pending)>max_files+16:
                        raise ValueError
                    continue
                if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1:
                    raise ValueError
                name = p.relative_to(base).as_posix()
                if name != _UNINSTALL:
                    size += info.st_size
                elif info.st_size>8*1024*1024:
                    raise ValueError
                inventory[name] = (p,info)
                if len(inventory)>max_files+1 or size>max_size:
                    raise ValueError
    uninstaller = inventory.pop(_UNINSTALL,None)
    builds = [v for v in _RELEASES if v.files==len(inventory) and v.size==size]
    if not builds or not {_EXE,"resources/app.asar","resources/bin/language_server.exe"} <= inventory.keys():
        raise ValueError
    if uninstaller:
        uhash = _digest(*uninstaller).hex()
        builds = [v for v in builds if v.uninstaller==uhash]
    if not builds:
        raise ValueError
    manifest = hashlib.sha256()
    for name in sorted(inventory):
        p,info = inventory[name]
        if locks is not None and os.name=="nt":
            # Keep validated file identities stable until the process has been
            # assigned to our Job and has shown profile and proxy evidence.
            import win32file, win32con
            handle = win32file.CreateFile(str(p),0x80,win32con.FILE_SHARE_READ,None,
                                          win32con.OPEN_EXISTING,0x00200000,None)
            locks.callback(handle.Close)
        manifest.update(name.encode("utf-8")+b"\0"+_digest(p,info))
    match = next((v for v in builds if v.payload==manifest.hexdigest()),None)
    if not match:
        raise ValueError
    return match


def identify():
    """Identify the registered application or one of its regular install paths."""
    if os.name!="nt":
        return desktop.DesktopInfo(False,reason="Antigravity 原生适配仅支持 Windows。")
    seen = set()
    found = False
    for exe in _candidates():
        if exe in seen or not exe.is_absolute() or exe.drive.startswith("\\\\"):
            continue
        seen.add(exe)
        try:
            if not exe.is_file():
                continue
            found = True
            release = _release(exe)
            return desktop.DesktopInfo(True,release.version,exe)
        except (ValueError,OSError,RuntimeError):
            continue
    reason = ("Antigravity 未匹配已验证的 Google 发行包，可能是其他版本或文件已变化。"
              if found else "未找到已安装的 Google Antigravity 桌面应用。")
    return desktop.DesktopInfo(False,reason=reason)


def _reject_existing(exe=None):
    try:
        for p in psutil.process_iter(["name"]):
            name = (p.info.get("name") or "").casefold()
            if name==_EXE.casefold():
                raise desktop.DesktopError("检测到已运行的 Antigravity，请先正常退出，再启动专属账号。")
            if exe and name=="language_server.exe":
                try:
                    image = Path(p.exe()).resolve()
                except psutil.NoSuchProcess:
                    continue
                if image==exe.parent/"resources"/"bin"/"language_server.exe":
                    raise desktop.DesktopError("当前安装仍有 Antigravity 语言服务运行，请先正常退出。")
    except (psutil.Error,OSError):
        raise desktop.DesktopError("无法排除已运行的 Antigravity 实例，已取消本次启动。") from None


def launch(profile_dir,port,*,trusted_root=None):
    """Launch only the native application. Do not attach to an old instance."""
    with desktop._LOCK:
        desktop._port(port)
        _reject_existing()
        info = identify()
        if not info.available or not info.executable:
            raise desktop.DesktopError(info.reason or "Antigravity 缺少可信启动文件。")
        with ExitStack() as locks:
            try:
                if _release(info.executable,locks).version!=info.version:
                    raise ValueError
            except Exception:
                raise desktop.DesktopError("无法锁定或复核 Antigravity 官方文件，已取消启动。") from None
            _reject_existing(info.executable)
            return desktop._run(info.executable,profile_dir,trusted_root,port,"antigravity")
