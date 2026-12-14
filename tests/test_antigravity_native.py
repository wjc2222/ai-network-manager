"""Synthetic install files only. Never launch an installed Google application."""
import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, MagicMock

from claude_net import antigravity as ag
from claude_net import desktop


class AntigravityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.base = self.root/"Installed Agent"
        self.exe = self.base/"Antigravity.exe"
        files = {"Antigravity.exe": b"synthetic stub", "resources/app.asar": b"synthetic archive",
                 "resources/bin/language_server.exe": b"synthetic executable", "locales/zh-CN.pak": b"locale"}
        digest = hashlib.sha256()
        for name in sorted(files):
            p=self.base/name
            p.parent.mkdir(exist_ok=True,parents=True)
            p.write_bytes(files[name])
            digest.update(name.encode("utf-8") + b"\0" + hashlib.sha256(files[name]).digest())
        release = ag._Release("1.2.3",len(files),sum(map(len,files.values())),digest.hexdigest(),
                              hashlib.sha256(b"clean uninstall").hexdigest(),"https://example.invalid/","fixture")
        self.patch_attr("_RELEASES",(release,))
        self.patch_attr("_candidates",lambda:iter([self.exe]))

    def patch_attr(self,name,value):
        p=patch.object(ag,name,value)
        p.start()
        self.addCleanup(p.stop)

    def test_icon_parser_rejects_ide_shortcuts_and_commands(self):
        self.assertEqual(ag._icon_path(f'"{self.exe}",0'),self.exe)
        self.assertEqual(ag._icon_path(f'{self.exe},0'),self.exe)
        for value in (f'"{self.exe}" --foo', "Antigravity.exe", str(self.base/"Antigravity IDE.exe"),
                      str(self.base/"chrome.exe"),str(self.base/"Antigravity.lnk"),
                      "https://example.invalid/Antigravity.exe",r"\\server\share\Antigravity.exe"):
            with self.subTest(value=value):
                self.assertIsNone(ag._icon_path(value))

    def test_full_payload_identity_and_tampering(self):
        self.assertEqual(ag._release(self.exe).version,"1.2.3")
        module=self.base/"resources/app.asar"
        b=module.read_bytes()
        module.write_bytes(b[:-1]+b"X")
        with self.assertRaises(ValueError): ag._release(self.exe)
        module.write_bytes(b)
        (self.base/"extra.dll").write_bytes(b"")
        with self.assertRaises(ValueError): ag._release(self.exe)

    def test_optional_uninstaller_is_verified(self):
        p=self.base/"Uninstall Antigravity.exe"
        p.write_bytes(b"clean uninstall")
        self.assertEqual(ag._release(self.exe).version,"1.2.3")
        p.write_bytes(b"wrong")
        with self.assertRaises(ValueError): ag._release(self.exe)

    def test_hardlink_substitution_is_rejected(self):
        os.link(self.exe,self.root/"duplicate.exe")
        with self.assertRaises(ValueError):ag._release(self.exe)

    @unittest.skipUnless(os.name=="nt","Windows registered client")
    def test_missing_and_untrusted_are_distinct(self):
        self.assertTrue(ag.identify().available)
        self.exe.rename(self.base/"held")
        self.assertIn("未找到",ag.identify().reason)
        self.exe.write_bytes(b"wrong")
        self.assertIn("未匹配",ag.identify().reason)

    @unittest.skipUnless(os.name=="nt","Windows NTFS")
    def test_junction_in_application_is_rejected(self):
        import _winapi
        target=self.root/"elsewhere"
        target.mkdir()
        _winapi.CreateJunction(str(target),str(self.base/"ignored"))
        with self.assertRaises(ValueError):ag._release(self.exe)

    @unittest.skipUnless(os.name=="nt","Windows native launch adapter")
    def test_native_handoff_uses_only_approved_exe_and_account_profile(self):
        profile=self.root/("1"*32)/"antigravity"
        unrelated=MagicMock(info={"name":"language_server.exe"})
        unrelated.exe.return_value=str(self.root/"other"/"language_server.exe")
        with patch.object(ag.psutil,"process_iter",return_value=[unrelated]), patch.object(desktop,"_run") as run:
            self.assertIs(ag.launch(profile,30123,trusted_root=self.root),run.return_value)
            run.assert_called_once_with(self.exe,profile,self.root,30123,"antigravity")

    def test_no_existing_instance_or_orphan_reuse(self):
        sibling=MagicMock(info={"name":"language_server.exe"})
        sibling.exe.return_value=str(self.base/"resources/bin/language_server.exe")
        for first,last in (([MagicMock(info={"name":"ANTIGRAVITY.EXE"})],[]),
                           ([],[MagicMock(info={"name":"Antigravity.exe"})]),([],[sibling])):
            with patch.object(ag.psutil,"process_iter",side_effect=[first,last]), \
                 patch.object(ag,"identify",return_value=desktop.DesktopInfo(True,"1.2.3",self.exe)), \
                 patch.object(desktop,"_run") as run:
                with self.assertRaises(desktop.DesktopError):ag.launch(self.root,1234)
                run.assert_not_called()

    def test_replacement_between_discovery_and_handoff_cannot_launch(self):
        prior = desktop.DesktopInfo(True,"1.2.3",self.exe)
        self.exe.write_bytes(b"tampered")
        with patch.object(ag,"identify",return_value=prior), patch.object(ag.psutil,"process_iter",return_value=[]), \
             patch.object(desktop,"_run") as run:
            with self.assertRaises(desktop.DesktopError):ag.launch(self.root,1234)
            run.assert_not_called()


if __name__=="__main__":
    unittest.main()
