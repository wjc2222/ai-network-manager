"""Synthetic ledger fixtures only. No user settings, network, or platform login."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from claude_net import store as s


class SecretBoundaryTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = s.Store(Path(directory.name) / "synthetic.dpapi")
        self.codec = self.enterContext(patch.object(self.store, "_protect", side_effect=lambda data, encrypt: data))

    def assert_rejected(self, data):
        path = self.store.path
        old = s._MAGIC + b'{"v":1}'
        path.write_bytes(old)
        self.codec.reset_mock()
        with self.assertRaisesRegex(ValueError, "^资料库只保存代理认证信息，不能保存应用登录凭据。$"):
            self.store.save(data)
        self.codec.assert_not_called()
        self.assertEqual(path.read_bytes(), old)

        legacy = s._MAGIC + json.dumps(data).encode()
        path.write_bytes(legacy)
        with self.assertRaisesRegex(ValueError, "^本机资料库内容有误，原文件已保留。$"):
            self.store.load()
        self.assertEqual(path.read_bytes(), legacy)
        self.assertEqual(list(path.parent.iterdir()), [path])

    def test_login_fields_rejected_on_read_and_write(self):
        for field in ("password", "passwd", "pwd", "openAI_password", "ChatGPT-Login-Password",
                      "gpt_account_password", "codexPassword", "anthropic_password",
                      "Claude_Login_Password", "Google Password", "gemini_login_password",
                      "antigravity_password", "Cookie", "cookies", "sessionCookie",
                      "session_key", "sessionId", "OAuth", "OAuthAccessToken",
                      "oauth_refresh_token", "idToken", "OPENAI_ID_TOKEN", "Session-Token",
                      "ｒｅｆｒｅｓｈ＿ＴＯＫＥＮ", "__Secure-next-auth.session-token",
                      "Authorization", "openai_api_key", "loginSession", "sessionTokenValue", "cookieHeader"):
            with self.subTest(field=field):
                self.assert_rejected({"accounts": ({"extra": [{field: "fixture-private"}]},)})

    def test_proxy_exceptions_do_not_extend_to_login_fields_or_headers(self):
        node = dict(type="http", server="edge.example.org", port=443, password="fixture-only")
        self.assert_rejected({"accounts": [node]})
        self.assert_rejected({"accounts": [{"extra": {"nodes": [node]}}]})
        for change in ({"type": "vless"}, {"server": ""}, {"password": {"value": "x"}},
                       {"obfs-password": "x"}, {"chatgpt_password": "x"}, {"sessionToken": "x"},
                       {"ws-opts": {"headers": {"Cookie": "fixture-private"}}},
                       {"headers": {"Authorization": "fixture-private"}}):
            with self.subTest(change=change):
                self.assert_rejected({"subscriptions": [{"nodes": [dict(node, **change)]}]})

    def test_proxy_credentials_and_opaque_values_survive_round_trip(self):
        common = dict(server="edge.example.org", port=443, password="session_token=fixture")
        home = dict(common, type="http", tls=True, username="fixture")
        nodes = [dict(common, type="trojan", network="ws", name="ChatGPT Password",
                      **{"ws-opts": {"path": "/cookie", "headers": {
                          "Host": "edge.example.org", "User-Agent": "fixture",
                          "Origin": "https://example.org", "Referer": "https://example.org/",
                          "Sec-WebSocket-Protocol": "fixture"}}}),
                 dict(common, type="hysteria2", name="OAuth", obfs="salamander",
                      **{"obfs-password": "fixture"}),
                 dict(common, type="ss", name="token", cipher="aes-128-gcm"),
                 dict(common, type="socks5", name="cookies", username="fixture")]
        state = dict(v=1, accounts=[dict(name="Cookie", residential=home, target="gpt_web")],
                     subscriptions=[dict(name="access_token", source="url", nodes=nodes,
                                         value="https://example.org/sub?token=fixture&password=x")],
                     privacy=True, reminders={"enabled": True, "days": 7})
        self.store.save(state)
        self.assertEqual(self.store.load(), state)
