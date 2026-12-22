"""Fetch the pinned upstream Mihomo binary once, or verify a local archive."""
import argparse
import gzip
import hashlib
import io
from pathlib import Path
import platform
import sys
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
from claude_net.bundled_core import MACOS_MIHOMO_SHA256, MIHOMO_SHA256, MIHOMO_VERSION

ARCHIVE_SHA256 = "e997417c2d50c45c314448e4749c52b912323f493f2580e475af7f9bda3dbf64"
ARCHIVE = f"mihomo-windows-amd64-v2-v{MIHOMO_VERSION}.zip"
MACOS_ARCHIVE_SHA256 = "060b64b0f2c9a310831db0fe4adb2878de67bfa606c311813c1f13966aa504b6"
MACOS_ARCHIVE = f"mihomo-darwin-arm64-v{MIHOMO_VERSION}.gz"
RELEASE = f"https://github.com/MetaCubeX/mihomo/releases/download/v{MIHOMO_VERSION}/"
LIMIT = 32 * 1024 * 1024


def prepare(archive, dest, *, macos=False):
    expected = MACOS_MIHOMO_SHA256 if macos else MIHOMO_SHA256
    archive_sha = MACOS_ARCHIVE_SHA256 if macos else ARCHIVE_SHA256
    url = RELEASE + (MACOS_ARCHIVE if macos else ARCHIVE)
    if dest.parent.resolve() != dest.parent or dest.is_symlink():
        raise ValueError("Use a local, unredirected core directory")
    if dest.exists():
        with dest.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != expected:
                raise ValueError(f"Unrecognized core/{dest.name}, move it aside before retrying")
        if macos:
            dest.chmod(0o755)
        return
    with (archive.open("rb") if archive else urllib.request.urlopen(url, timeout=90)) as stream:
        data = stream.read(LIMIT + 1)
    if len(data) > LIMIT or hashlib.sha256(data).hexdigest() != archive_sha:
        raise ValueError("Mihomo upstream archive SHA-256 mismatch")
    if macos:
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as z:
            exe = z.read(80 * 1024 * 1024)
    else:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            exe = z.read("mihomo-windows-amd64-v2.exe")
    if hashlib.sha256(exe).hexdigest() != expected:
        raise ValueError("Mihomo executable SHA-256 mismatch")
    dest.parent.mkdir(exist_ok=True)
    with dest.open("xb") as f:
        f.write(exe)
    if macos:
        dest.chmod(0o755)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    macos = sys.platform == "darwin"
    parser.add_argument("--archive", type=Path, help=f"Offline copy of {MACOS_ARCHIVE if macos else ARCHIVE}")
    args = parser.parse_args()
    if macos and platform.machine() != "arm64":
        parser.error("Use Apple Silicon with native arm64 Python.")
    prepare(args.archive, ROOT / "core" / ("mihomo" if macos else "mihomo.exe"), macos=macos)
    target = "macOS arm64" if macos else "Windows amd64 v2"
    print(f"Verified Mihomo {MIHOMO_VERSION} ({target})  {MACOS_MIHOMO_SHA256 if macos else MIHOMO_SHA256}")
