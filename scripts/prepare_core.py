"""Fetch the pinned upstream Windows binary once, or verify a local archive."""
import argparse
import hashlib
import io
from pathlib import Path
import sys
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
from claude_net.bundled_core import MIHOMO_SHA256, MIHOMO_VERSION

ARCHIVE_SHA256 = "e997417c2d50c45c314448e4749c52b912323f493f2580e475af7f9bda3dbf64"
ARCHIVE = f"mihomo-windows-amd64-v2-v{MIHOMO_VERSION}.zip"
URL = f"https://github.com/MetaCubeX/mihomo/releases/download/v{MIHOMO_VERSION}/{ARCHIVE}"
LIMIT = 32 * 1024 * 1024


def prepare(archive, dest):
    if dest.parent.resolve() != dest.parent or dest.is_symlink():
        raise ValueError("Use a local, unredirected core directory")
    if dest.exists():
        with dest.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != MIHOMO_SHA256:
                raise ValueError("Unrecognized core/mihomo.exe, move it aside before retrying")
        return
    with (archive.open("rb") if archive else urllib.request.urlopen(URL, timeout=90)) as stream:
        data = stream.read(LIMIT + 1)
    if len(data) > LIMIT or hashlib.sha256(data).hexdigest() != ARCHIVE_SHA256:
        raise ValueError("Mihomo upstream archive SHA-256 mismatch")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        exe = z.read("mihomo-windows-amd64-v2.exe")
    if hashlib.sha256(exe).hexdigest() != MIHOMO_SHA256:
        raise ValueError("Mihomo executable SHA-256 mismatch")
    dest.parent.mkdir(exist_ok=True)
    with dest.open("xb") as f:
        f.write(exe)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help=f"Offline copy of {ARCHIVE}")
    args = parser.parse_args()
    prepare(args.archive, ROOT / "core" / "mihomo.exe")
    print(f"Verified Mihomo {MIHOMO_VERSION} (Windows amd64 v2)  {MIHOMO_SHA256}")
