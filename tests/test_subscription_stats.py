"""Offline subscription metadata and card display regressions."""
from datetime import datetime
import unittest
from unittest.mock import MagicMock, patch

from claude_net import store
from claude_net.subscription_stats import apply_subscription_stats, describe_subscription_stats


class ProviderHeader(unittest.TestCase):
    def test_final_response_only_and_no_raw_provider_data(self):
        with (patch.object(store.socket, "create_connection"),
              patch.object(store.ssl, "create_default_context"),
              patch.object(store.http.client, "HTTPResponse") as tunnel,
              patch.object(store.http.client, "HTTPConnection") as connection):
            tunnel.return_value.status = 200
            dns, payload = MagicMock(), MagicMock()
            dns.read.return_value = b'{"Status":0,"Answer":[{"type":1,"data":"8.8.8.8"}]}'
            payload.read.return_value = b"synthetic"
            for response in (dns, payload):
                response.__enter__.return_value = response
                response.status = 200
            dns.getheader.side_effect = {"Subscription-Userinfo": "upload=8; download=8; total=33"}.get
            header = "Upload = 3; download=7; TOTAL=20; expire=1900000000; token=hidden"
            payload.getheader.side_effect = {"Subscription-Userinfo": header}.get
            connection.return_value.getresponse.side_effect = [dns, payload]
            metadata = {}
            store.fetch_subscription("https://provider.example.org/path?token=hidden",
                                     "http://127.0.0.1:7890", metadata=metadata)
            self.assertEqual(metadata, {"used_bytes": 10, "total_bytes": 20, "expiry": 1900000000})
            self.assertNotIn("Subscription-Userinfo", str(dns.getheader.call_args_list))

    def test_reused_metadata_does_not_retain_old_values(self):
        metadata = {"expiry": 1900000000, "used_bytes": 3, "total_bytes": 40}
        with patch.object(store, "_https_get", return_value=b"synthetic"):
            store.fetch_subscription("https://8.8.8.8/x", "http://127.0.0.1:7890", metadata=metadata)
        self.assertEqual(metadata, {})

    def test_ignore_invalid_or_ambiguous_counters_independently(self):
        for raw in (None, "upload=1,download=2; total=4", "total=3\r\n", "total=3;" + "x" * 4096,
                    "total=0", "total=2;TOTAL=2", "upload=3", "download=3",
                    "upload=9223372036854775807;download=1", "expire=01900000000"):
            with self.subTest(raw=raw):
                self.assertEqual(store._subscription_metadata(raw), {})
        for raw in ("-2", "１２", "+3", "0.5", "", "2;UPLOAD=3", "3;upload", "7" * 100):
            with self.subTest(raw=raw):
                header = f"upload={raw};download=10;total=30;expire=1900000000"
                self.assertEqual(store._subscription_metadata(header), {"total_bytes": 30, "expiry": 1900000000})
        self.assertEqual(store._subscription_metadata("upload=0;download=0;expire=0"), {"used_bytes": 0})


class SubscriptionDisplay(unittest.TestCase):
    def test_successful_refresh_is_local_time_and_preserves_manual_expiry(self):
        sub = {"source": "url", "value": "https://Provider.example.org:8443/private?token=hidden",
               "expiry_source": "manual", "expiry": "2030-01-01"}
        metadata = {"used_bytes": 1536 * 1024**2, "total_bytes": 10 * 1024**3, "expiry": 1900000000}
        with patch("claude_net.subscription_stats.time.time", return_value=1800000000):
            apply_subscription_stats(sub, metadata)
        info = describe_subscription_stats(sub)
        self.assertEqual(info.host, "provider.example.org")
        self.assertEqual(info.updated, datetime.fromtimestamp(1800000000).strftime("%Y-%m-%d %H:%M"))
        self.assertEqual((info.usage, info.percent), ("1.5 GB / 10 GB", 15))
        self.assertEqual(sub["expiry"], "2030-01-01")
        apply_subscription_stats(sub, {})
        self.assertNotIn("used_bytes", sub)
        self.assertNotIn("total_bytes", sub)
        self.assertEqual(describe_subscription_stats(sub).usage, "未提供")

    def test_legacy_and_file_subscriptions_have_no_invented_usage(self):
        sub = {"source": "file", "value": r"C:\hidden\private.yaml"}
        self.assertEqual(describe_subscription_stats(sub).updated, "暂无记录")
        apply_subscription_stats(sub, {"used_bytes": 22, "total_bytes": 88})
        info = describe_subscription_stats(sub)
        self.assertEqual((info.host, info.usage, info.percent), ("本地 YAML", "未提供", None))
        self.assertNotEqual(info.updated, "暂无记录")
        self.assertNotIn("hidden", repr(info))
        self.assertEqual(set(sub), {"source", "value", "updated_at"})

    def test_invalid_saved_values_never_reach_display(self):
        for value in ("https://user:hidden@provider.example.org/", "https://[hidden",
                      "https://hidden\\@site.org", "file:///private/hidden", None, {}):
            info = describe_subscription_stats({"source": "url", "value": value, "used_bytes": False,
                                                "total_bytes": "hidden", "updated_at": 10**30})
            self.assertEqual((info.host, info.updated, info.usage), ("远程订阅", "暂无记录", "未提供"))
            self.assertNotIn("hidden", repr(info))

    def test_partial_zero_and_over_limit_usage(self):
        for used, total, usage, percent in ((0, 100, "0 B / 100 B", 0), (120, 100, "120 B / 100 B", 100),
                                             (5, 0, "已用 5 B", None), (None, 150, "总量 150 B", None)):
            info = describe_subscription_stats({"source": "url", "used_bytes": used, "total_bytes": total})
            self.assertEqual((info.usage, info.percent), (usage, percent))
