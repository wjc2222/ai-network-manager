"""Launch an isolated application profile in a Windows Job or macOS process group.

The proxy settings constrain Chromium and proxy-aware libraries, not arbitrary
native code. This module neither installs a packet filter nor changes WinINET.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import socket
import stat
import struct
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit
from .targets import BROWSER_HOSTS, CHATGPT_URL, GEMINI_URL, TARGETS


class DesktopError(RuntimeError):
    pass


class DesktopStopError(DesktopError):
    """The app must not offer another account until stopping succeeds."""


@dataclass(frozen=True)
class DesktopInfo:
    available: bool
    version: str = ""
    executable: Path | None = None
    reason: str = ""


_KNOWN_EXE = "f604ea91b306f0a92d8be8af7fdf2ad91c25a520da5aee3178adef593f89bde9"
_KNOWN_ASAR = "f0058d0b13c4787a2f2c1684bbb48b7352efffc68a1e35d8ca574698afa90a63"
_MARK = ".claude-network-manager"
_BIND = ".claude-network-owner-v2"
_INDEX = ".profile-owners-v2"
_LEAVES = {t.kind:t.leaf for t in TARGETS.values()} | {"check": "web-check"}
_EDGE_KINDS = {TARGETS[key].kind for key, browser in BROWSER_HOSTS.items() if browser == "Edge"}
_CHROME_KINDS = {TARGETS[key].kind for key, browser in BROWSER_HOSTS.items() if browser == "Chrome"}
_WEB_KINDS = _EDGE_KINDS | _CHROME_KINDS
_GPT_KINDS = {"gpt_web", "gpt_chrome", "gpt_app"}
_EDGE_PROXY_POLICIES = ("ProxySettings", "ProxyMode", "ProxyServer", "ProxyPacUrl",
                        "ProxyBypassList", "ProxyOverrideRules")
_LOCK = threading.RLock()
_OPEN = set()
LIMITS = "只核验账户资料目录与应用的本机代理连接。MCP、Cowork、系统浏览器授权和原生辅助程序未获系统级断网保护。"


def _unbundle_path(env):
    base = getattr(sys, "_MEIPASS", None)
    if base:
        root = Path(base).resolve()
        for key in list(env):
            if key.upper() == "PATH":
                env[key] = os.pathsep.join(s for s in env[key].split(os.pathsep)
                    if s and not Path(s.strip('"')).resolve().is_relative_to(root))
    return env


@contextmanager
def _external_dll_path():
    # A frozen process's private DLL directory is inherited by external tools.
    # Clear it during CreateProcess only, then put the original search path back.
    if not getattr(sys, "_MEIPASS", None) or os.name != "nt":
        yield
        return
    import ctypes
    from ctypes import wintypes as wt
    dll = ctypes.WinDLL("kernel32", use_last_error=True)
    dll.GetDllDirectoryW.argtypes = (wt.DWORD, wt.LPWSTR)
    dll.SetDllDirectoryW.argtypes = (wt.LPCWSTR,)
    with _LOCK:
        current = ctypes.create_unicode_buffer(32768)
        if dll.GetDllDirectoryW(len(current), current) >= len(current) or not dll.SetDllDirectoryW(None):
            raise OSError("external process DLL path")
        try:
            yield
        finally:
            if not dll.SetDllDirectoryW(current.value or None):
                raise OSError("restore DLL path")


def _asar_support(path):
    """Read just package.json and the declared main module, with bounded reads."""
    with path.open("rb") as f:
        header = f.read(16)
        if len(header) != 16:
            return False
        _, hs, _, js = struct.unpack("<4I", header)
        if not (js <= hs <= 16*1024*1024 and hs >= js+8):
            return False
        root = json.loads(f.read(js))
        def member(name, limit):
            item = root
            for key in name.removeprefix("./").split("/"):
                item = item["files"][key]
            size, off = int(item["size"]), int(item["offset"])
            if size > limit or min(size, off) < 0 or 8+hs+off+size > path.stat().st_size:
                raise ValueError("ASAR bounds")
            f.seek(8+hs+off)
            return f.read(size)
        pkg = json.loads(member("package.json", 1_000_000))
        main = member(pkg["main"], 16_000_000)
        return bool(re.search(
            rb'(?:let|const|var) (\w+)=process\.env\.CLAUDE_USER_DATA_DIR;\w+\.app\.setPath\(["\']userData["\'],\1\)',
            main
        ) and b"if(!process.env.CLAUDE_USER_DATA_DIR)" in main and b"requestSingleInstanceLock(" in main)


def _hash(path):
    with path.open("rb") as f:
        d = hashlib.sha256()
        for block in iter(lambda: f.read(1024*1024), b""):
            d.update(block)
        return d.hexdigest()


def identify():
    if sys.platform == "darwin":
        return DesktopInfo(False, reason="macOS 暂不支持受管 Claude Desktop，请选择 Chrome 或 Edge 网页入口。")
    if os.name != "nt":
        return DesktopInfo(False, reason="仅支持 Windows。")
    # The registered package is resolved by Windows in the current user session.
    # Use static script text; paths returned by the query never become shell code.
    ps = Path(os.environ["ProgramFiles"]) / "PowerShell/7/pwsh.exe"
    if not ps.is_file():
        ps = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    script = r"""
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false)
$p=Get-AppxPackage -Name Claude | Where-Object PackageFamilyName -eq 'Claude_pzs8sxrjxfjjc' | Select-Object -First 1
if ($p) {
 $exe=Join-Path $p.InstallLocation 'app\Claude.exe'
 $cert=Get-AuthenticodeSignature -LiteralPath $exe
 [pscustomobject]@{exe=$exe;version=$p.Version.ToString();signed=($cert.Status -eq 'Valid' -and $cert.SignerCertificate.Subject -match 'O="Anthropic, PBC"');msix=$true;root=$p.InstallLocation} | ConvertTo-Json -Compress
} else {
 $app=Get-ChildItem -LiteralPath (Join-Path $env:LOCALAPPDATA 'AnthropicClaude') -Directory -Filter 'app-*' -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1
 if ($app) { $e=Get-Item -LiteralPath (Join-Path $app.FullName 'claude.exe'); $cert=Get-AuthenticodeSignature -LiteralPath $e.FullName; [pscustomobject]@{exe=$e.FullName;version=$e.VersionInfo.ProductVersion;signed=($cert.Status -eq 'Valid' -and $cert.SignerCertificate.Subject -match 'O="Anthropic, PBC"');msix=$false;root=$app.FullName} | ConvertTo-Json -Compress }
}
"""
    try:
        with _external_dll_path():
            proc = subprocess.Popen([str(ps), "-NoProfile", "-NonInteractive", "-Command", script],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=_unbundle_path(os.environ.copy()),
                    creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            stdout, _ = proc.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            raise
        if proc.returncode or not stdout.strip():
            return DesktopInfo(False, reason="未发现可识别的官方 Claude Desktop 安装。")
        x = json.loads(stdout.decode("utf-8-sig"))
        exe = Path(x["exe"]).resolve(strict=True)
        archive = exe.parent / "resources/app.asar"
        if not x["signed"]:
            return DesktopInfo(False, x["version"], exe, "Claude 发布者签名未通过。")
        # Future versions: verified store publisher, OS-controlled package folder,
        # expected entry point and main module with the actual isolation behavior.
        protected = (x["msix"] and exe.parent.parent == Path(x["root"]).resolve()
                     and exe.parent.name.lower() == "app"
                     and exe.parent.parent.parent.name.lower() == "windowsapps")
        known = protected or (_hash(exe) == _KNOWN_EXE and _hash(archive) == _KNOWN_ASAR)
        if not known or not _asar_support(archive):
            return DesktopInfo(False, x["version"], exe, "当前构建未验证独立用户目录接口，已拒绝使用默认资料。")
        return DesktopInfo(True, x["version"], exe)
    except (OSError, ValueError, KeyError, TypeError, struct.error, subprocess.SubprocessError):
        return DesktopInfo(False, reason="无法核实 Claude 安装、签名或账户目录支持。")


def supports(info=None):
    return (info or identify()).available


def _root():
    from .model import profile_root
    return profile_root()


def _reparse(p):
    try:
        attrs = p.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(attrs.st_mode) or bool(getattr(attrs, "st_file_attributes", 0) & 1024)


def _safe_path(value, root, kind):
    path, root = Path(value), Path(root)
    if (kind not in _LEAVES or not path.is_absolute() or not root.is_absolute()
            or ".." in path.parts or ".." in root.parts or path.drive.startswith("\\\\")
            or not path.is_relative_to(root) or path == root
            or any(":" in part or part.rstrip(" .") != part or Path(part).is_reserved()
                   for part in path.parts[1:])):
        raise DesktopError("拒绝使用账户根目录以外的资料。")
    parts = path.relative_to(root).parts
    if (len(parts) != 2 or parts[1] != _LEAVES[kind]
            or not re.fullmatch(r"[0-9a-f]{32}", parts[0])):
        raise DesktopError("账户编号或应用资料目录不匹配。")
    if any(_reparse(p) for p in (path, *path.parents, root/_INDEX)):
        raise DesktopError("资料目录包含重解析点。")
    if path.resolve(strict=False) != path:
        raise DesktopError("资料路径包含别名或重定向。")
    return path


def _record(root, path):
    return root/_INDEX/(path.parent.name + "-" + path.name + ".bin")


def _read_marker(path, limit=4096):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if (not stat.S_ISREG(info.st_mode) or _reparse(path) or info.st_nlink != 1
            or not 0 < info.st_size <= limit):
        raise DesktopError("资料归属标记无效。")
    with path.open("rb") as f:
        data = f.read(limit+1)
        if len(data) != info.st_size or not os.path.samestat(info,os.fstat(f.fileno())):
            raise DesktopError("检查期间资料标记发生变化。")
        return data


def _fingerprint(root, path, kind):
    # On Windows st_dev and st_ino identify a volume and file index. Include the
    # marker file itself, so replacing a marker with identical bytes is detected.
    ids = []
    for p in (root, path.parent, path, path/_MARK):
        info = p.lstat()
        if not info.st_ino or _reparse(p):
            raise DesktopError("无法确认资料目录身份。")
        ids.append([info.st_dev, info.st_ino])
    return json.dumps(["CNM2", kind, os.path.normcase(str(path)), ids],
                      ensure_ascii=True, separators=(",",":")).encode("ascii")


def _seal(data, encrypt):
    if sys.platform == "darwin":
        from .mac_vault import profile_seal
        return profile_seal(data, encrypt)
    if os.name=="nt":
        from .store import _dpapi
        return _dpapi(data, encrypt)
    # Permit portable file tests on platforms without a launcher.
    return data


def _status(path, root, kind):
    _safe_path(path,root,kind)
    record = _read_marker(_record(root,path))
    local = _read_marker(path/_BIND)
    marker = _read_marker(path/_MARK,128)
    if marker is None and record is None and local is None:
        if not path.exists() or (path.is_dir() and not any(path.iterdir())):
            return "未创建"
        raise DesktopError("目录已有未归属的内容，拒绝导入。")
    v1 = f"ClaudeNetworkManager/{kind}/v1\n".encode("ascii")
    v2 = f"ClaudeNetworkManager/{kind}/v2\n".encode("ascii")
    if marker is None or marker.replace(b"\r\n",b"\n") not in (v1,v2):
        raise DesktopError("账户应用类型或归属标记不匹配。")
    if kind in ("claude","edge","check") and record is None and local is None and marker.replace(b"\r\n",b"\n")==v1:
        return "旧版待核验"
    if not local or record != local or _seal(local,False) != _fingerprint(root,path,kind):
        raise DesktopError("目录已被复制、替换或归属记录异常，请保留原资料并检查。")
    return "已绑定"


def profile_status(account_dir, root):
    """Metadata and our small ownership records only. Never open app data."""
    result = {}
    for kind in (t.kind for t in TARGETS.values()):
        leaf = _LEAVES[kind]
        try:
            path = Path(account_dir)/leaf
            result[leaf] = _status(path,Path(root),kind)
            if result[leaf] != "未创建":
                _check_links(path, live=True)
        except (OSError, ValueError, TypeError, RuntimeError):
            result[leaf] = "异常"
    return result


def _inetcache_alias(path, link, info):
    # Windows creates exactly this hidden compatibility junction in an isolated
    # WinINET cache. Check the raw mount target as well as the real directory.
    if os.name!="nt" or getattr(info,"st_reparse_tag",None)!=stat.IO_REPARSE_TAG_MOUNT_POINT:
        return False
    required = (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM |
                stat.FILE_ATTRIBUTE_DIRECTORY | stat.FILE_ATTRIBUTE_REPARSE_POINT)
    if info.st_file_attributes & required != required:
        return False
    base = path/".cnm-home"/"AppData"/"Local"/"Microsoft"/"Windows"/"INetCache"
    if link != base/"Content.IE5":
        return False
    target = base/"IE"
    raw = os.readlink(link).removeprefix("\\\\?\\")
    if os.path.normcase(raw)!=os.path.normcase(str(target).removeprefix("\\\\?\\")):
        return False
    dest = target.lstat()
    return (stat.S_ISDIR(dest.st_mode) and not _reparse(target)
            and target.resolve(strict=True)==target and link.resolve(strict=True)==target)


def _check_links(path, *, live=False):
    # Inspect metadata, not file content. Never follow a junction, including
    # nested browser cache, Network/Cookies or CLI configuration redirections.
    if os.name == "nt":
        # _safe_path has already verified a canonical absolute path on a local
        # drive. Use extended paths only for this traversal, since Chromium's
        # own cache names can exceed MAX_PATH on an unmodified Windows install.
        path = Path("\\\\?\\" + str(path))
    pending = [path]
    while pending:
        current = pending.pop()
        if _reparse(current):
            raise DesktopError("资料中存在重解析点。")
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    try:
                        info = os.stat(entry.path, follow_symlinks=False)
                    except FileNotFoundError:
                        # Chromium cache eviction can race the read-only UI probe.
                        # Missing ownership files are still checked synchronously.
                        if live and entry.name not in (_MARK,_BIND):
                            continue
                        raise
                    if stat.S_ISLNK(info.st_mode) or getattr(info,"st_file_attributes",0)&1024:
                        if sys.platform == "darwin" and current == path:
                            from .mac_browser import chromium_marker
                            if chromium_marker(Path(entry.path), live):
                                continue
                        if _inetcache_alias(path, Path(entry.path), info):
                            continue  # Scan the real IE directory once, never follow the junction.
                        raise DesktopError("资料中存在重解析点，已拒绝启动。")
                    if stat.S_ISDIR(info.st_mode):
                        pending.append(Path(entry.path))
                    elif not stat.S_ISREG(info.st_mode) or info.st_nlink!=1:
                        raise DesktopError("资料文件存在硬链接或异常类型，已拒绝启动。")
        except FileNotFoundError:
            if not live or current==path:
                raise


def _write_new(path, data):
    with path.open("xb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def _profile(value, root, kind):
    try:
        root = Path(root)
        path = _safe_path(value,root,kind)
        status = _status(path,root,kind)
        if status == "未创建":
            path.mkdir(parents=True, exist_ok=True)
            _safe_path(path,root,kind)
            if any(path.iterdir()):
                raise DesktopError("创建时发现其他资料，已拒绝导入。")
            _write_new(path/_MARK, f"ClaudeNetworkManager/{kind}/v2\n".encode("ascii"))
        _check_links(path)
        if status != "已绑定":
            # v1 lacks an account identity. Bind the original folder in-place on
            # first use without importing, rewriting or deleting any login data.
            (root/_INDEX).mkdir(exist_ok=True)
            _safe_path(path,root,kind)
            data = _seal(_fingerprint(root,path,kind),True)
            _write_new(_record(root,path),data)
            _write_new(path/_BIND,data)
        if _status(path,root,kind)!="已绑定":
            raise DesktopError("无法完成资料归属绑定。")
        for p in _directories(path,kind):
            p.mkdir(parents=True,exist_ok=True)
            if _reparse(p) or p.resolve() != p:
                raise DesktopError("账户运行目录发生重定向。")
        return path
    except (OSError, ValueError) as exc:
        raise DesktopError("无法安全核实账户资料，未使用默认登录目录。") from exc


def _directories(path, kind):
    home = path/".cnm-home"
    dirs = [home, home/"AppData", home/"AppData"/"Local", home/"AppData"/"Roaming",
            home/"AppData"/"Local"/"Temp", home/".config", home/".cache", home/".local", home/".local"/"state"]
    if kind=="claude":
        dirs.append(path/"cli")
    return dirs


def _pin_profile(path, root, kind):
    # Deny rename/delete of these anchors while the app is using them. The
    # children must still be able to create normal files inside the directories.
    handles = []
    try:
        if os.name=="nt":
            import win32file, win32con
            for p in [root, path.parent, path, root/_INDEX, *_directories(path,kind),
                      path/_MARK, path/_BIND, _record(root,path)]:
                directory = p.is_dir()
                share = win32con.FILE_SHARE_READ | (win32con.FILE_SHARE_WRITE if directory else 0)
                h = win32file.CreateFile(str(p), 0x80, share, None, win32con.OPEN_EXISTING,
                      0x02000000 | 0x00200000, None)  # BACKUP_SEMANTICS | OPEN_REPARSE_POINT
                handles.append(h)
                if _reparse(p):
                    raise DesktopError("资料锚点已重定向。")
        if _status(path,root,kind)!="已绑定":
            raise DesktopError("资料归属发生变化。")
        return handles
    except Exception:
        for h in reversed(handles):
            h.Close()
        raise DesktopError("无法锁定专属资料目录，未启动应用。") from None


def _port(port):
    if type(port) is not int or not 1 <= port <= 65535:
        raise DesktopError("无效的代理端口。")
    return port


def _listener(port):
    if sys.platform == "darwin":
        from .checks import _owner
        try:
            _owner(_port(port))
        except Exception:
            raise DesktopError("未能核实专用代理的端口及进程归属。") from None
        return
    import psutil
    listeners = [c for c in psutil.net_connections(kind="tcp") if c.status == "LISTEN"
                 and c.laddr and c.laddr.port == _port(port)]
    if not listeners or any(c.laddr.ip != "127.0.0.1" for c in listeners):
        raise DesktopError("未发现仅监听 127.0.0.1 的账户代理。")


def _check_browser_policy(browser, path):
    """Mandatory policies can override both --proxy-server and --user-data-dir."""
    if sys.platform == "darwin":
        from .mac_browser import check_policy
        check_policy(browser, (*_EDGE_PROXY_POLICIES, "UserDataDir"))
        return
    if os.name != "nt":
        return
    import winreg
    try:
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                key = winreg.OpenKey(hive, path)
            except FileNotFoundError:
                continue
            with key:
                for name in (*_EDGE_PROXY_POLICIES, "UserDataDir"):
                    try:
                        winreg.QueryValueEx(key, name)
                    except FileNotFoundError:
                        continue
                    if name == "UserDataDir":
                        raise DesktopError(f"{browser} 资料目录策略可能导致账号共用，已取消受管网页启动。")
                    raise DesktopError(f"{browser} 代理策略可能覆盖专用线路，已取消受管网页启动。")
                # List policies can also be stored as numbered subkey values.
                try:
                    with winreg.OpenKey(key, "ProxyOverrideRules") as rules:
                        if winreg.QueryInfoKey(rules)[1]:
                            raise DesktopError(f"{browser} 路由策略可能覆盖专用线路，已取消受管网页启动。")
                except FileNotFoundError:
                    pass
    except OSError:
        raise DesktopError(f"无法核对 {browser} 代理策略，已取消受管网页启动。") from None


def check_edge_proxy_policy():
    _check_browser_policy("Edge", r"SOFTWARE\Policies\Microsoft\Edge")


def check_chrome_proxy_policy():
    _check_browser_policy("Chrome", r"SOFTWARE\Policies\Google\Chrome")


def _params(path, port, kind):
    proxy = f"http://127.0.0.1:{_port(port)}"
    # Start with a clean environment to avoid importing CLI credentials, custom
    # proxy overrides, CDP settings or Electron debugging flags from the caller.
    keep = ("SYSTEMDRIVE", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATH", "PATHEXT",
            "USERNAME", "USERDOMAIN", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432",
            "PROGRAMDATA", "ALLUSERSPROFILE", "COMPUTERNAME",
            "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS", "SESSIONNAME")
    env = {k: v for k, v in os.environ.items() if k.upper() in keep}
    home = path/".cnm-home"
    local = home/"AppData"/"Local"
    tmp = str(local/"Temp")
    env.update(USERPROFILE=str(home), HOME=str(home), HOMEDRIVE=home.drive,
               HOMEPATH=str(home)[len(home.drive):], APPDATA=str(home/"AppData"/"Roaming"),
               LOCALAPPDATA=str(local), TEMP=tmp, TMP=tmp, TMPDIR=tmp,
               XDG_CONFIG_HOME=str(home/".config"), XDG_CACHE_HOME=str(home/".cache"),
               XDG_STATE_HOME=str(home/".local"/"state"))
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        env[key] = proxy
    # Win32 environment lookups are case-insensitive.
    env["NO_PROXY"] = "127.0.0.1,localhost,::1"
    if sys.platform == "darwin":
        env.update(PATH="/usr/bin:/bin:/usr/sbin:/sbin", no_proxy=env["NO_PROXY"])
        for key in ("LANG", "USER", "LOGNAME"):
            if key in os.environ:
                env[key] = os.environ[key]
    if kind == "claude":
        env.update(CLAUDE_USER_DATA_DIR=str(path), CLAUDE_CONFIG_DIR=str(path / "cli"))
    flags = [f"--user-data-dir={path}", f"--proxy-server={proxy}",
             "--proxy-bypass-list=<-loopback>", "--disable-quic",
             "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
             "--disable-background-networking"]
    # Packaged Claude rejects host-resolver-rules at startup. Use the standard
    # fixed HTTP proxy and verify both the profile write and proxy connection.
    if kind in _WEB_KINDS:
        flags.append("--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1")
        # Reduce speculative work. The single fixed proxy (no DIRECT) and
        # host resolver mapping remain mandatory even when a feature changes.
        flags.append("--disable-features=PreconnectManagerDirectFastPath,PreconnectToSearch,"
                     "SearchEnginePreconnect2,PreconnectNonSearchOmniboxSuggestions,"
                     "LoadingPredictorUseLocalPredictions,LoadingPredictorUseOptimizationGuide,"
                     "LoadingPredictorPrefetch,NavigationPredictor,Prerender2")
    if kind == "antigravity":
        env["GEMINI_CLI_HOME"] = str(home)
        env["GOOGLE_CLOUD_CONFIG"] = str(home/".config"/"gcloud")
        env["CLOUDSDK_CONFIG"] = str(home/".config"/"gcloud")
    return flags, env


def _safe_url(url):
    if url is None:
        return "https://claude.ai/"
    try:
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
                or parsed.password is not None or any(ord(c)<33 for c in url)
                or "\\" in url or len(url)>8192):
            raise ValueError
    except (TypeError, ValueError):
        raise DesktopError("手动核验窗口只接受完整的 HTTPS 地址。") from None
    return url


class ManagedApp:
    def __init__(self, job, process, pid, mutex, kind, path):
        self._job, self._process, self.pid = job, process, pid
        self._mutex, self.kind, self.path = mutex, kind, path
        self.proxy_observed = False
        self.profile_observed = False
        self._pins = []
        self._stop_pending = False
        self._unassigned = False

    def _pids(self):
        import win32job
        if self._job is None:
            return set()
        return set(win32job.QueryInformationJobObject(self._job, win32job.JobObjectBasicProcessIdList))

    def is_running(self):
        with _LOCK:
            return bool(self._pids())

    def visible_windows(self):
        """Identify visible windows owned by this Job without reading their titles."""
        import win32gui, win32process
        if not _LOCK.acquire(blocking=False):
            return frozenset()
        try:
            members = self._pids()
        finally:
            _LOCK.release()
        if not members:
            return frozenset()
        visible = set()
        def inspect(hwnd, _):
            try:
                pid = win32process.GetWindowThreadProcessId(hwnd)[1]
                if pid in members and win32gui.IsWindowVisible(hwnd):
                    visible.add((pid, hwnd))
            except Exception:
                pass  # A window can close during enumeration.
            return True
        win32gui.EnumWindows(inspect, None)
        return frozenset(visible)

    def pids(self):
        """Current job membership, including the original root while it lives."""
        with _LOCK:
            return self._pids()

    def _connections(self, pids):
        import psutil
        for con in psutil.net_connections(kind="tcp"):
            if con.pid in pids:
                yield con.pid, con

    def audit(self, port):
        """Sample this Job's TCP peers. UDP/short-lived flows need OS enforcement."""
        import psutil
        with _LOCK:
            pids = self._pids()
            for pid, con in self._connections(pids):
                if not con.raddr:
                    continue
                peer = ipaddress.ip_address(con.raddr.ip.split("%", 1)[0])
                if getattr(peer, "ipv4_mapped", None) is not None:
                    peer = peer.ipv4_mapped
                if not peer.is_loopback:
                    self._close(False)
                    raise DesktopError("采样发现该应用进程组连接非回环地址，已立即停止本次进程组。")
                # Edge's native root also talks to Windows services independently
                # of Chromium. Its other loopback traffic stays "unverified" in
                # observe.sample. Enforce the exact proxy for network children.
                if (self.kind in _WEB_KINDS and pid != self.pid
                        and (con.raddr.ip != "127.0.0.1" or con.raddr.port != port)):
                    self._close(False)
                    raise DesktopError("发现受管网页连接专用代理以外的回环端口，已立即停止该窗口。")
                if (con.family == socket.AF_INET and con.status == psutil.CONN_ESTABLISHED
                        and con.raddr.ip == "127.0.0.1" and con.raddr.port == port):
                    self.proxy_observed = True

    def _close(self, graceful):
        import win32job, win32event
        if self._job is None:
            return
        self._stop_pending = True
        try:
            if self._unassigned and win32event.WaitForSingleObject(self._process,0)!=win32event.WAIT_OBJECT_0:
                # A suspended root rejected by AssignProcessToJobObject cannot
                # have run app code. Terminate only that owned process HANDLE.
                import win32process
                win32process.TerminateProcess(self._process,1)
            if graceful:
                import win32con, win32gui, win32process, win32api
                members = self._pids()
                def close(hwnd, _):
                    try:
                        if win32gui.IsWindowVisible(hwnd):
                            pid = win32process.GetWindowThreadProcessId(hwnd)[1]
                            if pid not in members:
                                return True
                            process = win32api.OpenProcess(0x1000, False, pid)
                            try:
                                if win32job.IsProcessInJob(process, self._job):
                                    win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
                            finally:
                                process.Close()
                    except Exception:
                        pass
                    return True
                try:
                    win32gui.EnumWindows(close, None)
                except Exception:
                    pass
                limit = time.monotonic()+3
                while self._pids() and time.monotonic()<limit:
                    time.sleep(.1)
            if self._pids():
                win32job.TerminateJobObject(self._job, 1)
            deadline = time.monotonic()+7
            while True:
                active = win32job.QueryInformationJobObject(
                    self._job,win32job.JobObjectBasicAccountingInformation)["ActiveProcesses"]
                if (not active and not self._pids()
                        and win32event.WaitForSingleObject(self._process,0)==win32event.WAIT_OBJECT_0):
                    break
                if time.monotonic()>=deadline:
                    raise TimeoutError
                time.sleep(.04)
        except Exception:
            # Never discard evidence or unlock this profile after a timeout.
            raise DesktopStopError("无法确认受管进程组已经全部退出，请重新停止后再切换账号。") from None
        for h in (self._job, self._process, *reversed(self._pins), self._mutex):
            if h is not None:
                h.Close()
        self._pins.clear()
        self._job = self._process = self._mutex = None
        self._stop_pending = False
        _OPEN.discard(self)

    def stop(self):
        with _LOCK:
            self._close(True)


def stop(handle):
    if not isinstance(handle, ManagedApp):
        raise DesktopError("只能关闭本管理器持有的账户进程。")
    handle.stop()


def ensure_stopped():
    """Resolve pending failed launches and assert no managed job is still live."""
    with _LOCK:
        for app in tuple(_OPEN):
            try:
                if not app._stop_pending and app.is_running():
                    raise DesktopStopError("仍有其他受管窗口正在运行，请先停止线路。")
                app._close(False)
            except DesktopStopError:
                raise
            except Exception:
                raise DesktopStopError("无法核实剩余受管窗口，请重试停止。") from None


def _spawn(exe, args, env, kind, path):
    if sys.platform == "darwin":
        from .mac_browser import spawn
        return spawn(exe, args, env, kind, path)
    import win32api, win32con, win32event, win32job, win32process
    from winerror import ERROR_ALREADY_EXISTS
    digest = hashlib.sha256(os.path.normcase(str(path)).encode("utf-8")).hexdigest()
    mutex = win32event.CreateMutex(None, False, "Local\\ClaudeNetworkManager_Profile_"+digest)
    if win32api.GetLastError() == ERROR_ALREADY_EXISTS:
        mutex.Close()
        raise DesktopError("该账户资料已有管理器正在使用。")
    job = proc = thread = app = None
    try:
        job = win32job.CreateJobObject(None, "")
        limits = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
        limits["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, limits)
        with _external_dll_path():
            proc, thread, pid, _ = win32process.CreateProcess(
                str(exe), subprocess.list2cmdline([str(exe), *args]), None, None, False,
                win32con.CREATE_SUSPENDED | win32con.CREATE_UNICODE_ENVIRONMENT,
                _unbundle_path(env), str(exe.parent), win32process.STARTUPINFO())
        win32job.AssignProcessToJobObject(job, proc)
        app = ManagedApp(job, proc, pid, mutex, kind, path)
        _OPEN.add(app)
        try:
            win32process.ResumeThread(thread)
        except Exception:
            app._close(False)
            raise DesktopError("受管进程未能恢复运行，已清理本次启动。") from None
        return app
    except Exception:
        if app is not None:
            # Resume failed; _close already confirmed shutdown or deliberately
            # retained the still-pending job for the next explicit stop.
            raise
        if proc is not None:
            pending = ManagedApp(job, proc, pid, mutex, kind, path)
            pending._unassigned = True
            _OPEN.add(pending)
            pending._close(False)
        else:
            if job is not None:
                job.Close()
            mutex.Close()
        raise DesktopError("未能创建并约束应用进程；未使用普通启动作为回退。") from None
    finally:
        if thread is not None:
            thread.Close()


def _unmanaged_claude():
    import psutil
    owned = set().union(*(a._pids() for a in _OPEN if a.kind == "claude"))
    return any((p.info["name"] or "").lower() == "claude.exe" and p.pid not in owned
               for p in psutil.process_iter(["name"]))


def _evidence(app, port, since):
    # Fail closed if the invocation was silently handed to an existing instance.
    # A cached file from a previous run is not evidence of this launch.
    limit = time.monotonic()+22
    while time.monotonic() < limit:
        pids = app._pids()
        if app.pid not in pids:
            break
        app.audit(port)
        for name in ("Local State", "Network", "Default", "Logs", "logs", "Crashpad",
                     "Preferences", "SingletonLock", "Session Storage", "Code Cache"):
            entry = app.path / name
            try:
                if sys.platform == "darwin" and name == "SingletonLock" and entry.is_symlink():
                    if entry.lstat().st_mtime >= since and os.readlink(entry).endswith(f"-{app.pid}"):
                        app.profile_observed = True
                elif entry.stat().st_mtime>=since:
                    app.profile_observed = True
                elif name in ("Logs","logs") and entry.is_dir():
                    app.profile_observed |= any(x.is_file() and x.stat().st_mtime>=since for x in entry.iterdir())
            except OSError:
                continue
        if app.proxy_observed and app.profile_observed:
            return
        time.sleep(.12)
    raise DesktopError("未在期限内同时观测到专属资料写入及本进程组的代理连接，已停止本次进程组。")


def _run(exe, path, root, port, kind, url=None):
    with _LOCK:
        if any(a._stop_pending for a in _OPEN):
            raise DesktopStopError("上一次停止尚未确认，请先重新停止。")
        _port(port)
        if kind in _GPT_KINDS and url is not None:
            raise DesktopError("ChatGPT 只接受管理器内置的启动地址。")
        if kind == "claude" and _unmanaged_claude():
            raise DesktopError("检测到非本管理器启动的 Claude，已取消；请自行退出后重试。")
        if kind in _EDGE_KINDS:
            check_edge_proxy_policy()
        elif kind in _CHROME_KINDS:
            check_chrome_proxy_policy()
            if (kind == "gemini_chrome" and url is not None) or (
                    kind == "chrome" and url not in (None, "https://claude.ai/", "https://browserleaks.com/webrtc")):
                raise DesktopError("Chrome 仅接受指定的受管网页。")
        _listener(port)
        root = Path(root or _root())
        path = _profile(path, root, kind)
        args, env = _params(path, port, kind)
        if kind in _WEB_KINDS:
            args += ["--no-first-run", "--no-default-browser-check", "--disable-extensions",
                     "--disable-sync"]
            if kind == "gpt_app":
                args.append("--app=" + CHATGPT_URL)
            elif kind in _GPT_KINDS:
                args += ["--new-window", CHATGPT_URL]
            else:
                args += ["--new-window", GEMINI_URL if kind in ("gemini_web", "gemini_chrome") else _safe_url(url)]
        since = time.time()
        app = _spawn_pinned(exe, args, env, kind, path, root)
        try:
            _evidence(app, port, since)
            return app
        except BaseException:
            app._close(False)
            raise


def _spawn_pinned(exe, args, env, kind, path, root):
    handles = _pin_profile(path, root, kind)
    try:
        app = _spawn(exe,args,env,kind,path)
    except BaseException:
        pending = next((a for a in _OPEN if a.path==path and a._stop_pending),None)
        if pending is not None:
            pending._pins.extend(handles)
        else:
            for handle in reversed(handles):
                handle.Close()
        raise
    app._pins = handles
    return app


def open_webcheck(account_dir,port,index):
    """Run Chromium in a separate app process, under its own Job and without account files."""
    import sys
    if type(index) is not int or not 0<=index<=3:raise DesktopError("未指定受支持的检测网站。")
    with _LOCK:
        if any(a._stop_pending for a in _OPEN):
            raise DesktopStopError("上一次停止尚未确认，请先重新停止。")
        _listener(_port(port))
        exe=Path(sys.executable)
        args=[] if getattr(sys,"frozen",False) else [str(Path(__file__).resolve().parents[1]/"main.py")]
        args+=["--web-check",str(port),str(index)]
        root=_root()
        key=_profile(Path(account_dir)/"web-check",root,"check")
        _,env=_params(key,port,"edge")
        env["PYINSTALLER_RESET_ENVIRONMENT"]="1"
        return _spawn_pinned(exe,args,env,"check",key,root)


def launch(account_dir, port, *, trusted_root=None):
    info = identify()
    if not info.available:
        raise DesktopError(info.reason)
    return _run(info.executable, account_dir, trusted_root, port, "claude")


def edge_executable():
    if sys.platform == "darwin":
        from .mac_browser import executable
        return executable("Edge")
    if os.name != "nt":
        raise DesktopError("仅支持 Windows 上的 Microsoft Edge。")
    for var in ("ProgramFiles(x86)", "ProgramFiles"):
        if os.environ.get(var):
            exe = Path(os.environ[var]) / "Microsoft/Edge/Application/msedge.exe"
            if exe.is_file():
                return exe
    raise DesktopError("未找到系统安装的 Microsoft Edge；不会改用默认浏览器。")


def open_browser(profile_dir, port, url=None, *, trusted_root=None):
    _safe_url(url)
    return _run(edge_executable(), profile_dir, trusted_root, port, "edge", url)


def open_gemini_web(profile_dir, port, *, trusted_root=None):
    return _run(edge_executable(), profile_dir, trusted_root, port, "gemini_web")


def chrome_executable():
    if sys.platform == "darwin":
        from .mac_browser import executable
        return executable("Chrome")
    if os.name != "nt":
        raise DesktopError("仅支持 Windows 上的 Google Chrome。")
    for var in ("ProgramFiles", "ProgramFiles(x86)"):
        if os.environ.get(var):
            exe = Path(os.environ[var]) / "Google/Chrome/Application/chrome.exe"
            if exe.is_absolute() and exe.is_file():
                return exe
    raise DesktopError("未找到系统安装的 Google Chrome，不会改用其他浏览器。")


def default_web_target():
    """Choose an initial browser once. Never fall back when launching an account."""
    try:
        edge_executable()
    except DesktopError:
        try:
            chrome_executable()
            return "chrome"
        except DesktopError:
            pass
    return "browser"


def open_chrome(profile_dir, port, url=None, *, trusted_root=None):
    return _run(chrome_executable(), profile_dir, trusted_root, port, "chrome", url)


def open_gemini_chrome(profile_dir, port, *, trusted_root=None):
    return _run(chrome_executable(), profile_dir, trusted_root, port, "gemini_chrome")


def open_gpt_web(profile_dir, port, *, trusted_root=None):
    return _run(edge_executable(), profile_dir, trusted_root, port, "gpt_web")


def open_gpt_chrome(profile_dir, port, *, trusted_root=None):
    return _run(chrome_executable(), profile_dir, trusted_root, port, "gpt_chrome")


def open_gpt_app(profile_dir, port, *, trusted_root=None):
    return _run(edge_executable(), profile_dir, trusted_root, port, "gpt_app")


def launch_antigravity(profile_dir, port, *, trusted_root=None):
    from . import antigravity
    return antigravity.launch(profile_dir, port, trusted_root=trusted_root)
