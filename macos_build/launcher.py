"""Entry point for the standalone Mac app and its offline packaging check."""
import os
import sys
from pathlib import Path

from main import run


def smoke_test():
    # No stored accounts, real Keychain, system proxy lookup or external probes.
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    import certifi
    import ssl
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from PySide6.QtWidgets import QApplication
    from claude_net import engine, checks
    from claude_net.guide import IMAGE_DIR
    from claude_net.window import MainWindow

    class Empty:
        def load(self):
            return {}

    app = QApplication([])
    win = MainWindow(Empty(), scan_local=False)
    win.show()
    for page in (0, 7, 5, 2, 8, 9, 10):
        win.goto(page)
        app.processEvents()
    win.close()
    if not list(IMAGE_DIR.glob("*.png")) or not Path(certifi.where()).is_file():
        raise RuntimeError("Guide images or CA bundle missing")
    ssl.create_default_context(cafile=certifi.where())
    AESGCM(AESGCM.generate_key(bit_length=256))
    if checks._core()[0] != "ok":
        raise RuntimeError("Core version check failed")
    local = dict(name="offline", type="http", server="proxy.example.com", port=1)
    core = engine.Engine(engine.find_core(), local, None, "", route="subscription")
    try:
        if not checks._owner(core.start()) or not core.alive():
            raise RuntimeError("Core ownership check failed")
    finally:
        core.stop()
    return 0


if __name__ == "__main__":
    sys.exit(smoke_test() if sys.argv[1:] == ["--mac-smoke-test"] else run(sys.argv))
