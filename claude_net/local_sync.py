"""Read cached Clash Verge profiles in the background; never edit Clash."""
from copy import deepcopy
from time import monotonic

from .model import by_id
from .verge_catalog import VergeScan, merge_verge, scan_verge


class LocalSync:
    def setup_scan(self, enabled):
        self.scan_enabled = enabled
        self.last_scan_at = None
        self.scan_message = ""
        self.scanning = False

    def scan_if_due(self):
        if not self.scan_enabled or not self._can_edit_route():
            return
        if self.last_scan_at is None or monotonic() - self.last_scan_at > 45:
            self.scan_subscriptions(auto=True)

    def scan_subscriptions(self, *, auto=False, sid=None):
        if not self._can_edit_route():
            return
        restore = False
        if not auto and not sid and self.state.get("ignored_verge"):
            restore = self.ask("要恢复之前从管理器移除的本机订阅吗？选择否将只更新其他订阅。")
        if not self._can_edit_route():
            return
        self.scan_message = ""
        self.scanning = True
        self.last_scan_at = monotonic()

        def read():
            # A read failure must not result in a partially rewritten subscription.
            try:
                return scan_verge()
            except (ValueError, OSError, RuntimeError):
                return VergeScan(failed=1)

        def commit(snapshot):
            if sid:
                sub = by_id(self.state["subscriptions"], sid)
                if not sub:
                    return
                rows = tuple(p for p in snapshot.profiles if p["verge_uid"] == sub.get("verge_uid"))
                if len(rows) != 1:
                    self.scan_message = "未找到对应的本机订阅，已保留原配置。"
                    return
                snapshot = VergeScan(rows)
            draft = deepcopy(self.state)
            result = merge_verge(draft, snapshot, restore=restore)
            if result.changed:
                # Merge runs on the UI thread against the latest state; no change of active account.
                if not self.save(lambda state: state.update(draft)):
                    self.scan_message = "同步未保存，仍在使用原配置。"
                    return
                self._proxy_times = {}
            if not auto or result.failed:
                self.scan_message = (f"发现 {len(snapshot.profiles)} 份本机订阅，新增 {result.added} 份，更新 {result.updated} 份。"
                                     if not sid else "已读取本机缓存。")
                if result.failed:
                    self.scan_message += f" {result.failed} 份未更新，请检查本机文件或固定节点。"
                if result.ignored:
                    self.scan_message += f" 已忽略 {result.ignored} 份曾移除的订阅。"
            if self.scan_message:
                self.log(self.scan_message)
        self.task(read, commit)
