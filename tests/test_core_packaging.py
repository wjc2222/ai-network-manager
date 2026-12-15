"""The release build never ships an arbitrary executable from the build host."""
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import packaging_support
from scripts import prepare_core


class CorePackaging(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.dest = self.root / "core" / "mihomo.exe"
        self.archive = self.root / "core.zip"
        self.payload = b"synthetic executable"
        with zipfile.ZipFile(self.archive, "w") as z:
            z.writestr("mihomo-windows-amd64-v2.exe", self.payload)
            z.writestr("ignored.yaml", "synthetic")
        self.enterContext(patch.object(prepare_core, "ARCHIVE_SHA256",
                                       hashlib.sha256(self.archive.read_bytes()).hexdigest()))
        for module in (prepare_core, packaging_support):
            self.enterContext(patch.object(module, "MIHOMO_SHA256",
                                           hashlib.sha256(self.payload).hexdigest()))
        self.enterContext(patch.object(packaging_support, "__file__", str(self.root / "build.py")))

    def test_offline_prepare_repeat_and_package(self):
        with self.assertRaises(RuntimeError):
            packaging_support.verified_binary()
        prepare_core.prepare(self.archive, self.dest)
        with patch("urllib.request.urlopen", side_effect=AssertionError):
            prepare_core.prepare(None, self.dest)
        self.assertEqual(list(self.dest.parent.iterdir()), [self.dest])
        self.assertEqual(packaging_support.verified_binary().read_bytes(), self.payload)

    def test_corrupt_download_and_bad_inner_digest_never_written(self):
        for field in ("ARCHIVE_SHA256", "MIHOMO_SHA256"):
            with patch.object(prepare_core, field, "0"*64), self.assertRaises(ValueError):
                prepare_core.prepare(self.archive, self.dest)
            self.assertFalse(self.dest.exists())

    def test_unrecognized_local_file_preserved_and_build_refused(self):
        self.dest.parent.mkdir()
        self.dest.write_bytes(b"other")
        with self.assertRaises(ValueError):
            prepare_core.prepare(self.archive, self.dest)
        with self.assertRaises(RuntimeError):
            packaging_support.verified_binary()
        self.assertEqual(self.dest.read_bytes(), b"other")

    def test_frozen_build_rejects_missing_native_timestamp_support(self):
        binary = self.root / "_internal" / "win32" / "win32file.pyd"
        binary.parent.mkdir(parents=True)
        binary.touch()
        with patch("PyInstaller.archive.readers.CArchiveReader") as reader:
            modules = {"claude_net.bundled_core", "win32con", "pywintypes"}
            reader.return_value.open_embedded_archive.return_value.toc = modules
            with self.assertRaisesRegex(RuntimeError, "win32timezone"):
                packaging_support.check_frozen_core(self.root)
            modules.add("win32timezone")
            packaging_support.check_frozen_core(self.root)
