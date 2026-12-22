"""Build and verify an Apple Silicon .app, then create a drag-install disk image."""
import hashlib
from importlib import metadata
import os
from pathlib import Path
import platform
import plistlib
import shutil
import subprocess
import sys
import sysconfig
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from claude_net import APP_NAME, APP_STEM, __version__
from claude_net.bundled_core import MACOS_MIHOMO_SHA256

DIST = ROOT / "dist"
WORK = ROOT / "build/macos"
IDENTITY = "io.github.wjc2222.ai-network-manager"


def run(*args, **kwargs):
    subprocess.run(args, cwd=ROOT, check=True, **kwargs)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def app_icon():
    from PySide6.QtWidgets import QApplication
    from claude_net.branding import artwork
    qt = QApplication.instance() or QApplication(["icon", "-platform", "offscreen"])
    iconset = WORK / "AppIcon.iconset"
    iconset.mkdir(parents=True, exist_ok=True)
    for width in (16, 32, 128, 256, 512):
        for scale, suffix in ((1, ""), (2, "@2x")):
            if not artwork(width * scale).save(str(iconset / f"icon_{width}x{width}{suffix}.png")):
                raise RuntimeError("Cannot render app icon")
    out = WORK / "AppIcon.icns"
    run("iconutil", "-c", "icns", iconset, "-o", out)
    return out


def notices(resources):
    dest = resources / "licenses"
    dest.mkdir()
    for name in ("LICENSE", "THIRD_PARTY_NOTICES.md", "macos_build/requirements.lock"):
        shutil.copyfile(ROOT / name, dest / Path(name).name)
    shutil.copyfile(Path(sysconfig.get_path("stdlib")) / "LICENSE.txt", dest / "CPython.txt")
    for path in (ROOT / "windows_build/licenses").glob("*.txt"):
        if "WebEngine" not in path.name:
            shutil.copyfile(path, dest / path.name)
    for name in ("pyinstaller", "psutil", "PyYAML", "cryptography", "cffi", "certifi", "pycparser"):
        package = metadata.distribution(name)
        files = [f for f in package.files if f.name.startswith(("LICENSE", "COPYING"))]
        if not files:
            raise RuntimeError(f"License missing for {name}")
        for f in files:
            shutil.copyfile(package.locate_file(f), dest / (name + "-" + f.name + ".txt"))


def build():
    if sys.platform != "darwin" or platform.machine() != "arm64":
        raise SystemExit("Use arm64 Python on an Apple Silicon Mac")
    core = ROOT / "core/mihomo"
    if core.is_symlink() or digest(core) != MACOS_MIHOMO_SHA256:
        raise SystemExit("Run scripts/prepare_core.py first")
    DIST.mkdir(exist_ok=True)
    WORK.mkdir(parents=True, exist_ok=True)
    stage = WORK / "image"
    stage.mkdir(exist_ok=True)
    app = stage / (APP_STEM + ".app")
    run(sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
        "--target-architecture", "arm64", "--windowed", "--onedir", "--name", APP_STEM,
        "--osx-bundle-identifier", IDENTITY, "--icon", app_icon(),
        "--specpath", WORK, "--workpath", WORK / "work", "--distpath", WORK / "frozen",
        "--paths", ROOT, "--exclude-module", "PySide6.QtWebEngineCore",
        "--exclude-module", "PySide6.QtWebEngineWidgets",
        "--add-data", f"{ROOT / 'claude_net/guide_images'}:claude_net/guide_images",
        ROOT / "macos_build/launcher.py")
    if app.exists():
        shutil.rmtree(app)
    (WORK / "frozen" / app.name).rename(app)
    contents = app / "Contents"
    plist = contents / "Info.plist"
    info = plistlib.loads(plist.read_bytes())
    info.update(CFBundleName=APP_NAME, CFBundleDisplayName=APP_NAME,
                CFBundleShortVersionString=__version__, CFBundleVersion=__version__,
                LSMinimumSystemVersion="13.0", CFBundleDevelopmentRegion="zh_CN",
                NSHighResolutionCapable=True)
    plist.write_bytes(plistlib.dumps(info))
    resources = contents / "Resources"
    # Keep the vendor Mach-O and its signature byte-for-byte intact.
    (resources / "core").mkdir()
    binary = resources / "core/mihomo"
    shutil.copyfile(core, binary)
    binary.chmod(0o755)
    notices(resources)
    run("codesign", "--force", "--sign", "-", "--timestamp=none", app)
    run("codesign", "--verify", "--deep", "--strict", app)
    if digest(binary) != MACOS_MIHOMO_SHA256:
        raise RuntimeError("Bundled Mihomo changed during packaging")
    with tempfile.TemporaryDirectory() as home:
        run(contents / "MacOS" / APP_STEM, "--mac-smoke-test", timeout=75,
            env={"HOME": str(Path(home).resolve()), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"})
    link = stage / "Applications"
    if not link.is_symlink():
        link.symlink_to("/Applications")
    if os.readlink(link) != "/Applications" or set(stage.iterdir()) != {link, app}:
        raise RuntimeError("Unexpected disk image contents")
    image = DIST / f"AI-Network-Manager-{__version__}-macOS-arm64.dmg"
    run("hdiutil", "create", "-ov", "-volname", f"{APP_NAME} {__version__}",
        "-srcfolder", stage, "-format", "UDZO", "-fs", "HFS+", image)
    run("hdiutil", "verify", image)
    line = f"{digest(image)}  {image.name}\n"
    (DIST / f"SHA256SUMS-{__version__}.txt").write_text(line, encoding="ascii")
    print(line, end="")


if __name__ == "__main__":
    build()
