"""Run the offline regression suite with disposable Mac profiles and a fake Keychain."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def main():
    if sys.platform != "darwin":
        raise SystemExit("Use scripts/check.ps1 on Windows")
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    with tempfile.TemporaryDirectory() as home:
        home = str(Path(home).resolve())
        os.environ.update(QT_QPA_PLATFORM="offscreen", HOME=home, LOCALAPPDATA=home,
                          APPDATA=home, TMPDIR=home)
        from claude_net import mac_vault
        with patch.object(mac_vault, "keychain_item", return_value=(0, b"M" * 32)):
            suite = unittest.defaultTestLoader.discover("tests")
            result = unittest.TextTestRunner(verbosity=2).run(suite)
            return int(not result.wasSuccessful())


if __name__ == "__main__":
    sys.exit(main())
