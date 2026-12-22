"""Release pins and platform-specific file checks for the managed Mihomo executable."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import stat
import sys


MIHOMO_VERSION = "1.19.33"
MIHOMO_SHA256 = "0b4c7353057a78de8a09db445351aadec7d72a4f48adc7d99691f3c5ff74d3da"
MACOS_MIHOMO_SHA256 = "f3e8ae41397c08cbf900ce1f7c8a168285d29954e9bca5d84d69a2b2561adfe9"
REPAIR = "请重新安装完整的 Mac 应用。" if sys.platform == "darwin" else "请重新安装或完整解压 ZIP 包。"


class CoreError(RuntimeError):
    """Safe diagnostics for the engine."""


_verified = None


def _sha256(handle):
    import win32file
    digest = hashlib.sha256()
    while chunk := win32file.ReadFile(handle, 1024 * 1024)[1]:
        digest.update(chunk)
    return digest.hexdigest()


def _mac_pin(stack, path, for_owner):
    """Keep the verified descriptor open and reject changes across process creation."""
    global _verified

    def identity():
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_mode & (stat.S_ISUID | stat.S_ISGID)
                or not os.access(path, os.X_OK) or path.resolve(strict=True) != path
                or not os.path.samestat(info, path.lstat())):
            raise CoreError("内核路径、文件链接或执行权限异常，已拒绝使用。")
        return (path, info.st_dev, info.st_ino, info.st_ctime_ns,
                info.st_mtime_ns, info.st_size, MACOS_MIHOMO_SHA256)

    def unchanged():
        try:
            if identity() != before:
                raise CoreError("内置内核已变化，请重新验证线路。")
        except (OSError, ValueError, RuntimeError):
            raise CoreError("无法确认内置内核文件未被更换。") from None

    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        stream = stack.enter_context(os.fdopen(fd, "rb"))
        before = identity()
        if for_owner and _verified == before:
            return
        if hashlib.file_digest(stream, "sha256").hexdigest() != MACOS_MIHOMO_SHA256:
            raise CoreError("内置 Mihomo 内核 SHA-256 校验失败，" + REPAIR)
        unchanged()
        _verified = before
        stack.callback(unchanged)
    except CoreError:
        raise
    except FileNotFoundError:
        raise CoreError("缺少内置内核 core/mihomo，" + REPAIR) from None
    except (OSError, ValueError, RuntimeError):
        raise CoreError("无法安全读取内核，请检查文件权限和路径。") from None


def pin(stack, path: Path, *, bundled: bool, for_owner: bool):
    """Keep the validated file open until stack exit."""
    if sys.platform == "darwin":
        if not bundled:
            raise CoreError("Mac 版只支持内置 Mihomo 内核。")
        return _mac_pin(stack, path, for_owner)
    try:
        import win32con as wc
        import win32file as wf
    except ImportError:
        raise CoreError("内核校验组件缺失，" + REPAIR) from None

    global _verified
    if not path.is_absolute() or path.drive.startswith("\\\\") or ".." in path.parts:
        raise CoreError("内核路径无效，请使用本机安装目录。")
    try:
        # Open from the volume down. Reject junctions/symlinks on the handles
        # themselves and deny rename/delete through process creation.
        for part in (*reversed(path.parents[:-1]), path):
            directory = part != path
            flags = wf.FILE_FLAG_OPEN_REPARSE_POINT
            share = wc.FILE_SHARE_READ
            if directory:
                flags |= wf.FILE_FLAG_BACKUP_SEMANTICS
                # Permit existing directory writers (e.g. AppData), never
                # FILE_SHARE_DELETE. The executable itself is read-only.
                share |= wc.FILE_SHARE_WRITE
            handle = wf.CreateFile(str(part), 0x80 if directory else wc.GENERIC_READ,
                                   share, None, wc.OPEN_EXISTING, flags, None)
            stack.callback(handle.Close)
            info = wf.GetFileInformationByHandle(handle)
            if (info[0] & wc.FILE_ATTRIBUTE_REPARSE_POINT
                    or bool(info[0] & wc.FILE_ATTRIBUTE_DIRECTORY) != directory):
                raise CoreError("内核路径发生重定向或类型异常，已拒绝使用。")
        if info[7] != 1 or path.resolve(strict=True) != path:
            raise CoreError("内核路径或文件链接异常，已拒绝使用。")
        if bundled:
            stat = path.stat()
            identity = (path, stat.st_dev, stat.st_ino, stat.st_ctime_ns,
                        stat.st_mtime_ns, stat.st_size, MIHOMO_SHA256)
            # Only repeated listener checks may reuse a prior digest. Never
            # trust metadata alone for -v, launch, or explicit discovery.
            if for_owner and _verified == identity:
                return
            if _sha256(handle) != MIHOMO_SHA256:
                raise CoreError("内置 Mihomo 内核 SHA-256 校验失败，" + REPAIR)
            _verified = identity
    except CoreError:
        raise
    except ImportError:
        raise CoreError("内核校验组件不完整，" + REPAIR) from None
    except (wf.error, OSError, ValueError, RuntimeError):
        raise CoreError("无法安全读取或锁定内核，请检查文件权限和占用情况。") from None
