"""Offline macOS vault, proxy selection and cache tests. Never touch the login Keychain."""
import ctypes
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

if sys.platform == "darwin":
    from claude_net import bridge, mac_native, mac_proxy, mac_vault, store, verge_catalog


@unittest.skipUnless(sys.platform == "darwin", "macOS only")
class MacVault(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, HOME=tmp, LOCALAPPDATA="unused"))
        self.vault = store.Store()
        self.assertEqual(self.vault.path, Path(tmp) / "Library/Application Support/ClaudeNetworkManager/state.enc")
        self.item = self.enterContext(patch.object(mac_vault, "keychain_item"))
        self.record = {"subscriptions": [{"value": "https://example.org/sub?token=synthetic-secret"}]}

    def test_key_created_for_first_save_only(self):
        self.assertEqual(self.vault.load(), {})
        self.item.assert_not_called()
        self.item.side_effect = [(-25300, None), (0, None)]
        self.vault.save(self.record)
        first = self.vault.path.read_bytes()
        self.assertNotIn(b"synthetic-secret", first)
        self.assertFalse(self.vault.path.stat().st_mode & 0o077)
        self.assertFalse(self.vault.path.parent.stat().st_mode & 0o077)
        key, = self.item.call_args.args
        self.assertEqual(len(key), 32)
        self.item.side_effect = None
        self.item.return_value = (0, key)
        self.vault.save(self.record)
        self.assertNotEqual(first, self.vault.path.read_bytes())
        self.assertEqual(store.Store().load(), self.record)

    def test_missing_denied_or_corrupt_keys_preserve_ciphertext(self):
        self.item.return_value = (0, b"M" * 32)
        self.vault.save(self.record)
        blob = self.vault.path.read_bytes()
        for response in ((-25300, None), (-25293, None), (0, b"bad")):
            self.item.return_value = response
            self.item.reset_mock()
            with self.assertRaises(OSError):
                self.vault.load()
            with self.assertRaises(OSError):
                self.vault.save({})
            self.assertEqual(self.vault.path.read_bytes(), blob)
            self.assertTrue(all(not call.args for call in self.item.call_args_list))
        self.item.return_value = (0, b"N" * 32)
        with self.assertRaises(ValueError):
            self.vault.load()
        self.assertEqual(self.vault.path.read_bytes(), blob)

    def test_separate_profile_and_state_domains_and_reject_corruption(self):
        self.item.return_value = (0, b"M" * 32)
        marker = mac_vault.profile_seal(b'{"v":1}', True)
        self.assertEqual(mac_vault.profile_seal(marker, False), b'{"v":1}')
        self.vault.save(self.record)
        blob = self.vault.path.read_bytes()
        for invalid in (mac_vault.STATE_MAGIC + marker, blob[:-1], b"CNM-DPAPI-1\0" + marker):
            self.vault.path.write_bytes(invalid)
            with self.assertRaises(ValueError):
                self.vault.load()
            self.assertEqual(self.vault.path.read_bytes(), invalid)

    def test_creation_race_and_access_denied(self):
        existing = b"V" * 32
        self.item.side_effect = [(-25300, None), (-25299, None), (0, existing)]
        self.assertEqual(mac_vault._key(create=True), existing)
        self.item.side_effect = [(-25293, None)]
        with self.assertRaises(OSError):
            self.vault.save(self.record)
        self.assertFalse(self.vault.path.exists())

    def test_native_dictionary_and_data_without_calling_security_services(self):
        def read(_query, output):
            ctypes.cast(output, mac_native._ref)[0] = mac_native._data(None, b"M" * 32, 32)
            return 0

        with (patch.object(mac_native, "_copy", read),
              patch.object(mac_native, "_add", return_value=0) as add):
            self.assertEqual(mac_native.keychain_item(), (0, b"M" * 32))
            self.assertEqual(mac_native.keychain_item(b"M" * 32), (0, None))
            add.assert_called_once()


@unittest.skipUnless(sys.platform == "darwin", "macOS only")
class MacProxy(unittest.TestCase):
    def setUp(self):
        self.settings = dict(HTTPEnable=1, HTTPProxy="localhost", HTTPPort=7890,
                             HTTPSEnable=1, HTTPSProxy="127.0.0.1", HTTPSPort=7890)
        self.read = self.enterContext(patch.object(mac_proxy, "proxy_settings", return_value=self.settings))

    def test_settings_support_loopback_only(self):
        self.assertEqual(mac_proxy.system_proxy(), (1, "http=127.0.0.1:7890;https=127.0.0.1:7890", False))
        self.assertEqual(store._proxy_address(None), ("127.0.0.1", 7890))
        self.settings.update(HTTPSProxy="::1", HTTPSPort=8417)
        self.assertEqual(store._proxy_address(None), ("::1", 8417))
        for bad in ({"HTTPSProxy": "8.8.8.8"}, {"HTTPSProxy": "user:pass@localhost"},
                    {"HTTPSPort": 65536}, {"ProxyAutoConfigEnable": 1}, {"ProxyAutoDiscoveryEnable": 1},
                    {"HTTPEnable": 0, "HTTPSEnable": 0}):
            self.read.return_value = dict(self.settings, **bad)
            with self.assertRaises(ValueError):
                store._proxy_address(None)

    def test_bridge_rejects_split_scoped_or_unrepresentable_settings(self):
        self.read.return_value = {}
        self.assertEqual(bridge.baseline(), {"mode": "system", "proxy": "DIRECT", "bypass": []})
        self.read.return_value = dict(self.settings, ExceptionsList=["*.local"], ExcludeSimpleHostnames=1)
        self.assertEqual(bridge.baseline(), {"mode": "system", "proxy": "PROXY 127.0.0.1:7890",
                                             "bypass": ["*.local", "<local>"]})
        for bad in ({"HTTPSEnable": 0}, {"HTTPSPort": 7891}, {"SOCKSEnable": 1},
                    {"ProxyAutoConfigEnable": 1}, {"__SCOPED__": {"en0": {}}},
                    {"ExceptionsList": ["https://example.org/private"]},
                    {"HTTPPort": bridge.PORT, "HTTPSPort": bridge.PORT}):
            self.read.return_value = dict(self.settings, **bad)
            self.assertEqual(bridge.baseline(), {"mode": "unsupported"})

    def test_listener_uses_only_named_processes_without_system_wide_permission(self):
        from claude_net import proxy_pages as pages

        known = {1: "unrelated", 2: "verge-mihomo"}
        address = SimpleNamespace(ip="127.0.0.1", port=7890)
        conn = SimpleNamespace(status=pages.psutil.CONN_LISTEN, laddr=address)
        with (patch.object(pages.psutil, "net_connections", side_effect=AssertionError),
              patch.object(pages.psutil, "Process") as process):
            process.return_value.net_connections.return_value = [conn]
            self.assertTrue(pages._clash_listener(known, address.ip, address.port))
            process.assert_called_once_with(2)
            process.return_value.net_connections.side_effect = pages.psutil.AccessDenied()
            self.assertFalse(pages._clash_listener(known, address.ip, address.port))

    def test_verge_case_aliases_cannot_bind_ambiguous_rows(self):
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, HOME=home):
            base = Path(home) / "Library/Application Support/io.github.clash-verge-rev.clash-verge-rev"
            (base / "profiles").mkdir(parents=True)
            (base / "profiles.yaml").write_text(
                "items:\n- {uid: a, type: local, file: a.yaml}\n- {uid: b, type: remote, file: A.yaml}\n")
            (base / "profiles/a.yaml").write_text(
                "proxies:\n- {name: sample, type: http, server: example.org, port: 443}\n")
            self.assertEqual(verge_catalog.scan_verge(), verge_catalog.VergeScan(failed=2))
