"""Subscription card data, derived without network or file access."""
from dataclasses import dataclass
from datetime import datetime
import time

from .store import MAX_TRAFFIC_BYTES, _subscription_target


@dataclass(frozen=True)
class SubscriptionStats:
    host: str
    updated: str
    usage: str
    percent: int | None
    used_bytes: int | None
    total_bytes: int | None


def _traffic(source, data):
    if source != "url" and not (source == "file" and data.get("verge_uid")):
        return None, None
    used, total = data.get("used_bytes"), data.get("total_bytes")
    if type(used) is not int or not 0 <= used <= MAX_TRAFFIC_BYTES:
        used = None
    if type(total) is not int or not 0 < total <= MAX_TRAFFIC_BYTES:
        total = None
    return used, total


def apply_subscription_stats(sub, metadata):
    """Call in the successful import transaction. Do not carry stale usage forward."""
    used, total = _traffic(sub.get("source"), metadata)
    sub["updated_at"] = int(time.time())
    for key, value in (("used_bytes", used), ("total_bytes", total)):
        if value is None:
            sub.pop(key, None)
        else:
            sub[key] = value
    remaining = metadata.get("remaining_bytes")
    if type(remaining) is int and 0 <= remaining <= MAX_TRAFFIC_BYTES:
        sub["remaining_bytes"] = remaining
    else:
        sub.pop("remaining_bytes", None)


def _volume(size):
    if size < 1024:
        return f"{size} B"
    for unit in ("KB", "MB", "GB", "TB", "PB", "EB"):
        size /= 1024
        if size < 1024:
            return f"{size:.2f}".rstrip("0").rstrip(".") + " " + unit


def describe_subscription_stats(sub):
    source = sub.get("source")
    host = "Clash Verge" if sub.get("verge_uid") else "本地 YAML"
    if source == "url":
        try:
            _, host, _ = _subscription_target(sub.get("value"))
        except ValueError:
            host = "远程订阅"
    stamp = sub.get("updated_at")
    updated = "暂无记录"
    if type(stamp) is int and 946684800 <= stamp <= 4102444799:
        updated = datetime.fromtimestamp(stamp).strftime("%Y-%m-%d %H:%M")
    used, total = _traffic(source, sub)
    remaining = sub.get("remaining_bytes")
    percent = None
    if used is not None and total is not None:
        usage = f"{_volume(used)} / {_volume(total)}"
        percent = min(100, used * 100 // total)
    elif type(remaining) is int and 0 <= remaining <= MAX_TRAFFIC_BYTES:
        usage = f"剩余 {_volume(remaining)}"
    elif used is not None:
        usage = f"已用 {_volume(used)}"
    elif total is not None:
        usage = f"总量 {_volume(total)}"
    else:
        usage = "未提供"
    return SubscriptionStats(host, updated, usage, percent, used, total)
