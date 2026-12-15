"""Display the source order without making rejected YAML entries routable."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog
from .dialog_shell import DialogShell
from .model import node_label
from .theme import button, label, row, divider


def catalog_rows(sub):
    nodes = sub.get("nodes", [])
    catalog = sub.get("catalog")
    if not isinstance(catalog, list) or not catalog:
        return list(nodes)
    result, seen = [], set()
    for entry in catalog:
        if not isinstance(entry, dict):
            return list(nodes)
        index = entry.get("index")
        if type(index) is int and 0 <= index < len(nodes) and index not in seen:
            result.append(nodes[index])
            seen.add(index)
        elif entry.get("unavailable"):
            result.append(dict(name=entry["name"], type=entry["type"], unavailable=entry["unavailable"]))
        else:
            return list(nodes)
    return result if len(seen) == len(nodes) else list(nodes)


def node_positions(sub):
    """Route-only tables use the same ordinals as the complete catalog."""
    return {node["name"]: ordinal for ordinal, node in enumerate(catalog_rows(sub), 1)
            if "unavailable" not in node}


def masked_names(window):
    if getattr(window, "discreet", False):
        return True
    return getattr(window, "mask_subscription_names",
                   window.state.get("hide_nodes", window.state.get("privacy", False)))


def _show(window, title, glyph, owner, facts, text):
    dialog = QDialog(window)
    dialog.setAttribute(Qt.WA_DeleteOnClose)
    dialog.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
    dialog.setObjectName("catalogDialog")
    shell = DialogShell(dialog, title, glyph, width=468)
    if owner:
        shell.add_owner(owner)
    for key, value in facts:
        left, right = label(key, "sub"), label(str(value), "value")
        right.setTextFormat(Qt.PlainText)
        right.setWordWrap(True)
        shell.fields.addLayout(row(left, None, right))
    shell.fields.addWidget(divider())
    info = label(text, "sub")
    info.setWordWrap(True)
    shell.fields.addWidget(info)
    ok = button("知道了", "primary", dialog.accept, "check")
    ok.setMinimumWidth(102)
    shell.outer.addLayout(row(None, ok))
    dialog.shell = shell
    dialog.open()
    return dialog


def unavailable_dialog(window, item):
    private = getattr(window, "discreet", False) or getattr(window, "private", False) or (
        getattr(window, "node_view", {}).get("private", getattr(window, "mask_subscription_names", False)))
    cause = item.get("unavailable", "当前内核不支持此配置")
    return _show(window, "此节点暂不可用", "route", "" if private else node_label(item["name"]),
                 [("节点协议", item.get("type", "未知").upper()), ("原因", cause)],
                 "可以选择同一订阅中的其他节点，或更新订阅后重试。原来的节点选择已保留。")


def import_details(window, sub):
    entries = catalog_rows(sub)
    count = len(sub.get("nodes", []))
    facts = [("订阅条目", len(entries)), ("支持的条目", count)]
    if len(entries) > count:
        facts.append(("暂不可用", len(entries) - count))
    for reason, n in sub.get("skipped", {}).items():
        facts.append((reason, n))
    owner = "" if getattr(window, "discreet", False) else sub.get("name", "")
    return _show(window, "订阅详情", "layers", owner, facts,
                 "按订阅原顺序展示。点击暂不可用的节点可查看具体原因。" if len(entries)>count
                 else "节点延时与家宽整条线路的核验耗时分开测量。")
