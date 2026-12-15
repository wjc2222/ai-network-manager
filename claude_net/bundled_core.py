"""Release pin and Windows file locks for the managed Mihomo executable."""
from __future__ import annotations

import hashlib
from pathlib import Path


MIHOMO_VERSION = "1.19.33"
MIHOMO_SHA256 = "0b4c7353057a78de8a09db445351aadec7d72a4f48adc7d99691f3c5ff74d3da"
REPAIR = "请重新安装或完整解压 ZIP 包。"


class CoreError(RuntimeError):
    """Safe diagnostics for the engine."""


_verified = None


def _sha256(handle):
    import win32file
    digest = hashlib.sha256()
    while chunk := win32file.ReadFile(handle, 1024 * 1024)[1]:
        digest.update(chunk)
    return digest.hexdigest()


def pin(stack, path: Path, *, bundled: bool, for_owner: bool):
    """Keep the exact file and its directory chain pinned until stack exit."""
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
