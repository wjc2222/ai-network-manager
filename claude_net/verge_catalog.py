"""Offline Clash Verge profile discovery. Never fetch or retain an index URL."""
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
import os
from pathlib import Path
import re
import stat
import sys
import unicodedata

import yaml

from .model import node_label, replace_subscription, uid
from .store import (MAX_SUBSCRIPTION, MAX_TRAFFIC_BYTES, _LimitedLoader,
                    _subscription_metadata, parse_subscription_report)


@dataclass(frozen=True)
class VergeScan:
    profiles: tuple[dict, ...] = field(default=(), repr=False)
    failed: int = 0


@dataclass
class VergeSync:
    added: int = 0
    updated: int = 0
    failed: int = 0
    ignored: int = 0

    @property
    def changed(self):
        return bool(self.added or self.updated)


_EXPIRY = re.compile(r"^(?:套餐|订阅|账户|账号|服务)?(?:到期(?:日期|时间)?|过期时间|有效期至?)\s*[:：]?\s*"
                     r"(20[0-9]{2})[-./年]([0-9]{1,2})[-./月]([0-9]{1,2})(?![0-9])")
_LEFT = re.compile(r"^(?:剩余流量|流量剩余|可用流量)\s*[:：]?\s*([0-9]{1,16}(?:\.[0-9]{1,6})?)"
                   r"\s*([KMGTPE]?)I?B\b", re.I)


def filter_info_nodes(nodes, metadata=None):
    """Read provider hints without hiding, reordering or renaming any entry."""
    dates, amounts = set(), set()
    for node in nodes:
        label = re.sub(r"^[\W_]+", "", node["name"])
        expiry = _EXPIRY.match(label)
        left = _LEFT.match(label)
        if expiry:
            try:
                dates.add(date(*map(int, expiry.groups())).isoformat())
            except ValueError:
                pass
        elif left:
            value, unit = left.groups()
            size = int(Decimal(value) * 1024 ** ("", "K", "M", "G", "T", "P", "E").index(unit.upper()))
            if size <= MAX_TRAFFIC_BYTES:
                amounts.add(size)
    if metadata is not None:
        if len(dates) == 1:
            metadata["node_expiry"] = dates.pop()
        if len(amounts) == 1:
            metadata["remaining_bytes"] = amounts.pop()
    return nodes


class _IndexLoader(_LimitedLoader):
    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise ValueError()
        return super().compose_node(parent, index)


def _checked(path, *, directory=False):
    info = path.lstat()
    check = stat.S_ISDIR if directory else stat.S_ISREG
    if (not check(info.st_mode) or (not directory and info.st_nlink > 1)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError()
    return info


def _read(path, limit):
    if _checked(path).st_size > limit:
        raise ValueError()
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError()
    return raw


def _reference(item, directory):
    key, filename = item.get("uid"), item.get("file")
    if (not isinstance(key, str) or not re.fullmatch(r"[\w-]{1,128}", key)
            or not isinstance(filename, str) or not re.fullmatch(r"[\w-][\w.-]{0,200}\.ya?ml", filename, re.I)
            or re.match(r"^(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])\.", filename, re.I)):
        raise ValueError()
    path = directory / filename
    info = _checked(path)
    name = node_label(item.get("name"), "Clash 订阅").strip()
    if any(c in name for c in "/\\@<>?"):
        name = "Clash 订阅"
    sub = dict(name=name[:70], source="file", value=str(path), verge_uid=key)
    stamp = item.get("updated")
    if type(stamp) is not int or not 946684800 <= stamp <= 4102444799:
        stamp = int(info.st_mtime)
    if 946684800 <= stamp <= 4102444799:
        sub["updated_at"] = stamp
    extra = item.get("extra")
    if isinstance(extra, dict):
        values = [f"{k}={extra[k]}" for k in ("upload", "download", "total", "expire")
                  if type(extra.get(k)) is int]
        sub.update(_subscription_metadata(";".join(values)))
        if "expiry" in sub:
            sub["expiry_source"] = "verge"
    return sub


_INVALID = (OSError, ValueError, TypeError, UnicodeError, yaml.YAMLError, RecursionError, OverflowError)


def _normalized_path(path):
    text = os.path.normcase(os.path.normpath(path))
    # Default macOS volumes ignore case and Unicode normalization differences.
    return unicodedata.normalize("NFC", text).casefold() if sys.platform == "darwin" else text


def _references(base):
    if base is None:
        appdata = (Path.home() / "Library" / "Application Support" if sys.platform == "darwin"
                   else os.environ.get("APPDATA"))
        if not appdata:
            return [], 0
        base = Path(appdata) / "io.github.clash-verge-rev.clash-verge-rev"
    base = Path(base)
    if not base.is_absolute() or str(base).startswith(("\\\\", "//")):
        return [], 1
    directory = base / "profiles"
    try:
        _checked(base, directory=True)
        index = _read(base / "profiles.yaml", 1_000_000)
    except FileNotFoundError:
        return [], 0
    except _INVALID:
        return [], 1
    try:
        doc = yaml.load(index, Loader=_IndexLoader)
        if not isinstance(doc, dict) or not isinstance(doc.get("items"), list):
            return [], 1
        _checked(directory, directory=True)
    except _INVALID + (AttributeError, LookupError):
        # Explicit malformed YAML scalar tags may fail inside PyYAML's constructors.
        return [], 1
    refs, failed = [], 0
    # Count references before checking the files. A broken row must not
    # redirect a bound UID to a different cache that happens to exist.
    items = [item for item in doc["items"] if isinstance(item, dict)]
    keys = Counter(item["uid"] for item in items if isinstance(item.get("uid"), str))
    paths = Counter(_normalized_path(item["file"]) for item in items
                    if isinstance(item.get("file"), str))
    for item in items:
        if item.get("type") not in ("remote", "local"):
            continue
        try:
            key, filename = item.get("uid"), item.get("file")
            if (not isinstance(key, str) or keys[key] != 1 or not isinstance(filename, str)
                    or paths[_normalized_path(filename)] != 1):
                raise ValueError()
            refs.append(_reference(item, directory))
        except _INVALID:
            failed += 1
    return refs, failed


def profile_choices(base=None):
    """Keep the original (label, filename) picker API without loading nodes on the UI thread."""
    choices = []
    for ref in _references(base)[0]:
        name = ref["name"]
        if "expiry" in ref:
            name = name[:64] + datetime.fromtimestamp(ref["expiry"]).strftime(" · %Y-%m-%d")
        choices.append((name, ref["value"]))
    return choices


def scan_verge(base=None):
    refs, failed = _references(base)
    profiles = []
    for sub in refs:
        try:
            raw = _read(Path(sub["value"]), MAX_SUBSCRIPTION)
            catalog = []
            nodes, skipped = parse_subscription_report(raw, catalog=catalog)
            hints = {}
            filter_info_nodes(catalog, hints)
            if not catalog:
                raise ValueError()
            if "expiry" not in sub and "node_expiry" in hints:
                sub.update(expiry=hints["node_expiry"], expiry_source="verge")
            if "used_bytes" in sub and "total_bytes" in sub:
                sub["remaining_bytes"] = max(0, sub["total_bytes"] - sub["used_bytes"])
            elif "remaining_bytes" in hints:
                sub["remaining_bytes"] = hints["remaining_bytes"]
            sub.update(nodes=nodes, skipped=skipped, catalog=catalog)
            profiles.append(sub)
        except _INVALID:
            failed += 1
    return VergeScan(tuple(profiles), failed)


def ignore_verge(state, sub):
    key = sub.get("verge_uid")
    if key and key not in state.get("ignored_verge", []):
        state.setdefault("ignored_verge", []).append(key)


def _path_key(sub):
    value = sub.get("value")
    if sub.get("source") == "file" and isinstance(value, str):
        return _normalized_path(value)


def merge_verge(state, scan, *, restore=False):
    """Apply an offline snapshot to a save transaction. Never prune absent records."""
    report = VergeSync(failed=scan.failed)
    subs = state["subscriptions"]
    ignored = state.get("ignored_verge", [])
    for row in scan.profiles:
        key = row["verge_uid"]
        path = _path_key(row)
        matches = [sub for sub in subs if sub.get("verge_uid") == key or _path_key(sub) == path]
        if len(matches) > 1 or (matches and (matches[0].get("verge_uid", key) != key
                                             or matches[0].get("source") != "file")):
            report.failed += 1
            continue
        if not matches and key in ignored and not restore:
            report.ignored += 1
            continue
        if matches:
            sub = matches[0]
            new = {**sub, **row, "name": sub["name"]}
            for field_name in ("used_bytes", "total_bytes", "remaining_bytes"):
                if field_name not in row:
                    new.pop(field_name, None)
            if "expiry" in sub and sub.get("expiry_source", "manual") == "manual":
                new["expiry"] = sub["expiry"]
                if "expiry_source" not in sub:
                    new.pop("expiry_source", None)
                else:
                    new["expiry_source"] = "manual"
            if new != sub or key in ignored:
                if not row["nodes"] and (state.get("pending_front", {}).get("sub") == sub["id"]
                        or any(a.get("sub") == sub["id"] for a in state["accounts"])):
                    report.failed += 1
                    continue
                if row["nodes"] and sub["nodes"] != row["nodes"]:
                    try:
                        replace_subscription(state, sub["id"], row["nodes"])
                    except ValueError:
                        report.failed += 1
                        continue
                sub.clear()
                sub.update(new)
                report.updated += 1
        else:
            subs.append(dict(row, id=uid()))
            report.added += 1
        if key in ignored:
            ignored.remove(key)
    return report
