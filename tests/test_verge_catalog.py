"""Synthetic, offline Clash Verge cache and migration regressions."""
from copy import deepcopy
from datetime import datetime
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import yaml

from claude_net.model import fingerprint, validate_owners, verge_profiles
from claude_net.reminders import apply_subscription_expiry, validate_reminders
from claude_net.subscription_stats import apply_subscription_stats, describe_subscription_stats
from claude_net.verge_catalog import (VergeScan, filter_info_nodes, ignore_verge,
                                      merge_verge, scan_verge)


def node(name="线路 @原名", port=443, kind="http"):
    return dict(name=name, server="example.org", type=kind, port=port)


def item(key="abc", **more):
    return dict({"uid": key, "type": "remote", "file": key + ".yaml", "name": "同名订阅",
                 "url": "https://example.org/?token=hidden", "updated": 1800000000}, **more)


class VergeCatalog(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, APPDATA=tmp, HOME=tmp))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("offline")))
        parent = Path(tmp) / "Library/Application Support" if sys.platform == "darwin" else Path(tmp)
        self.base = parent / "io.github.clash-verge-rev.clash-verge-rev"
        self.cache = self.base / "profiles"
        self.cache.mkdir(parents=True)
        self.state = dict(accounts=[], subscriptions=[], selected="")

    def index(self, *items):
        (self.base / "profiles.yaml").write_text(yaml.safe_dump(dict(items=list(items))), encoding="utf-8")

    def profile(self, key="abc", nodes=None):
        path = self.cache / (key + ".yaml")
        path.write_text(yaml.safe_dump(dict(proxies=[node()] if nodes is None else nodes)), encoding="utf-8")
        return str(path)

    def test_four_same_names_keep_independent_dates_and_provider_stats(self):
        refs = []
        for i in range(4):
            key = "profile" + str(i)
            refs.append(item(key, extra=dict(expire=1900000000 + i * 86400, upload=0,
                                              download=10, total=100)))
            self.profile(key, [node("套餐到期：2031-12-31"), node("剩余流量：3 GB"), node()])
        self.index(*refs)
        labels = [name for name, _ in verge_profiles()]
        self.assertEqual(len(set(labels)), 4)
        self.assertIn(datetime.fromtimestamp(1900000000).strftime("%Y-%m-%d"), labels[0])
        scan = scan_verge()
        self.assertEqual((len(scan.profiles), scan.failed), (4, 0))
        self.assertNotIn("hidden", str(scan.profiles))
        self.assertNotIn("profile0", repr(scan))
        self.assertEqual(merge_verge(self.state, scan).added, 4)
        self.assertEqual(len({s["id"] for s in self.state["subscriptions"]}), 4)
        self.assertFalse(merge_verge(self.state, scan_verge()).changed)
        validate_owners(self.state)
        for i, sub in enumerate(self.state["subscriptions"]):
            self.assertEqual(sub["expiry"], refs[i]["extra"]["expire"])
            self.assertEqual(sub["updated_at"], refs[i]["updated"])
            self.assertEqual(sub["remaining_bytes"], 90)
            self.assertEqual(describe_subscription_stats(sub).percent, 10)
            self.assertEqual([n["name"] for n in sub["catalog"]],
                             ["套餐到期：2031-12-31", "剩余流量：3 GB", "线路 @原名"])
            self.assertEqual(len(sub["nodes"]), 3)

    def test_fallback_even_for_unsupported_rows_without_changing_order(self):
        self.index(item(type="local", updated=False, extra={"expire": -1, "upload": True, "download": 5}))
        rows = [node("剩余流量：1.5 GiB", kind="other"), node("套餐到期：2032/2/29", kind="other")]
        path = self.profile(nodes=rows)
        scan = scan_verge(self.base)
        self.assertEqual(merge_verge(self.state, scan).added, 1)
        sub = self.state["subscriptions"][0]
        self.assertEqual(sub["nodes"], [])
        self.assertEqual([n["name"] for n in sub["catalog"]], [n["name"] for n in rows])
        self.assertEqual(sub["expiry"], "2032-02-29")
        self.assertEqual(sub["updated_at"], int(Path(path).stat().st_mtime))
        self.assertEqual(describe_subscription_stats(sub).usage, "剩余 1.5 GB")
        validate_owners(self.state)

    def test_ordinary_file_and_header_priority_conflicts_and_invalid_dates(self):
        rows = [node("套餐到期：2031-02-28"), node("剩余流量: 0 B"), node("流量线路到期 2033-01-01")]
        data = {}
        self.assertIs(filter_info_nodes(rows, data), rows)
        self.assertEqual(data, dict(node_expiry="2031-02-28", remaining_bytes=0))
        sub = dict(source="file")
        apply_subscription_expiry(sub, data)
        apply_subscription_stats(sub, data)
        self.assertEqual(sub["expiry"], "2031-02-28")
        self.assertEqual(describe_subscription_stats(sub).usage, "剩余 0 B")
        validate_reminders(dict(subscriptions=[sub]))
        sub["source"] = "url"
        apply_subscription_expiry(sub, dict(expiry=1900000000))
        apply_subscription_expiry(sub, data)
        self.assertEqual(sub["expiry"], 1900000000)
        conflicting = {}
        filter_info_nodes(rows + [node("有效期至 2031.02.27"), node("剩余流量：12 KB")], conflicting)
        filter_info_nodes([node("到期：2031年02月29日")], conflicting)
        self.assertEqual(conflicting, {})

    def test_legacy_same_file_keeps_id_alias_manual_date_and_unrelated_rows(self):
        self.index(item(extra=dict(expire=1900000000)))
        path = self.profile()
        legacy = dict(id="a"*32, source="file", name="手动名称", value=path, nodes=[node()],
                      expiry="2035-01-01", custom="preserved")
        unrelated = dict(legacy, id="b"*32, source="url")
        self.state["subscriptions"].extend([legacy, unrelated])
        self.assertEqual(merge_verge(self.state, scan_verge()).updated, 1)
        self.assertEqual((legacy["id"], legacy["name"], legacy["custom"]), ("a"*32, "手动名称", "preserved"))
        self.assertNotIn("expiry_source", legacy)
        self.assertNotIn("verge_uid", unrelated)
        legacy["expiry_source"] = "manual"
        self.profile("renamed")
        self.index(item(file="renamed.yaml", extra=dict(expire=2000000000)))
        self.assertEqual(merge_verge(self.state, scan_verge()).updated, 1)
        self.assertEqual(legacy["expiry"], "2035-01-01")
        self.assertEqual(legacy["value"], str(self.cache / "renamed.yaml"))
        self.assertFalse(merge_verge(self.state, VergeScan()).changed)
        self.assertEqual(len(self.state["subscriptions"]), 2)
        validate_owners(self.state)

    def test_fixed_and_pending_route_are_never_replaced_silently(self):
        self.index(item())
        self.profile()
        merge_verge(self.state, scan_verge())
        sub = self.state["subscriptions"][0]
        binding = dict(sub=sub["id"], front=fingerprint(sub["nodes"][0]))
        self.state["pending_front"] = binding
        for rows in ([node(port=444)], [node(kind="other")]):
            self.profile(nodes=rows)
            original = deepcopy(self.state)
            report = merge_verge(self.state, scan_verge())
            self.assertEqual((report.failed, report.changed), (1, False))
            self.assertEqual(self.state, original)
        self.state["accounts"].append(self.state.pop("pending_front"))
        self.profile(nodes=[node(port=444)])
        self.assertEqual(merge_verge(self.state, scan_verge()).failed, 1)
        self.assertEqual(sub["nodes"], [node()])

    def test_ignored_subscription_restored_only_on_request(self):
        self.index(item())
        self.profile()
        scan = scan_verge()
        merge_verge(self.state, scan)
        ignore_verge(self.state, self.state["subscriptions"].pop())
        self.assertEqual(merge_verge(self.state, scan).ignored, 1)
        self.assertEqual(self.state["subscriptions"], [])
        self.assertEqual(merge_verge(self.state, scan, restore=True).added, 1)
        self.assertFalse(self.state.get("ignored_verge"))

    def test_index_conflicts_escape_nonprofiles_and_broken_cache_are_isolated(self):
        self.profile()
        self.profile("script")
        self.profile("dup")
        (self.base / "outside.yaml").write_bytes((self.cache / "abc.yaml").read_bytes())
        (self.cache / "bad.yaml").write_bytes(b"not a profile")
        self.index(item(name="https://example.org/private"), item("script", type="script"),
                   item("conflict", file="script.yaml"),
                   item("bad"), item("dup"), item("dup2", file="dup.yaml"),
                   item("escape", file="../outside.yaml"), item("win", file=r"..\outside.yaml"),
                   item("unc", file=r"\\example.org\share.yaml"), item("ads", file="abc.yaml:other.yaml"))
        scan = scan_verge()
        self.assertEqual((len(scan.profiles), scan.failed), (1, 8))
        self.assertEqual(scan.profiles[0]["name"], "Clash 订阅")
        self.assertEqual(len(verge_profiles()), 2)
        for index in (b"items: []\nother: *undefined", b"items: [", b"items: &x [*x]", b"x"*1000001,
                      b"items: [!!timestamp nope]", b"items: [!!bool nope]", b"items: [!!int '']"):
            (self.base / "profiles.yaml").write_bytes(index)
            self.assertEqual(scan_verge(), VergeScan(failed=1))

    def test_missing_duplicate_cannot_redirect_bound_uid(self):
        self.profile("orig")
        self.index(item("orig"))
        merge_verge(self.state, scan_verge())
        before = deepcopy(self.state)
        self.profile("other", [node("别的订阅")])
        self.index(item("orig",file="missing.yaml"), item("orig",file="other.yaml"))
        snap = scan_verge()
        self.assertEqual((len(snap.profiles), snap.failed), (0, 2))
        self.assertFalse(merge_verge(self.state, snap).changed)
        self.assertEqual(before, self.state)

    def test_hard_link_is_not_a_profile(self):
        self.profile()
        os.link(self.cache / "abc.yaml", self.base / "outside.yaml")
        self.index(item())
        self.assertEqual(scan_verge(), VergeScan(failed=1))
