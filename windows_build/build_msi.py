"""Build an offline, per-user MSI from the verified Windows x64 onedir (CPython 3.11)."""
import argparse
import ctypes
import os
import shutil
import stat
import sys
import uuid
from contextlib import chdir
from pathlib import Path
from tempfile import TemporaryDirectory

import msilib as msi
from msilib import add_data, schema, sequence

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from claude_net import APP_NAME, APP_STEM, INSTALLER_KEY, __version__

# The version sequence restarted at 0.1.0. Detect old installations without
# treating a higher legacy version as a downgrade or overwriting its files.
LEGACY_UPGRADE_CODE = "{51B8037F-908E-4864-B5C9-8DC04C04AD50}"
UPGRADE_CODE = "{3BE0FCDA-3748-409E-BED3-05E4126D8932}"
PUBLISHER = "wjc2222"
EXE = APP_STEM + ".exe"
ICON = "brand.ico"


def guid(name):
    return "{" + str(uuid.uuid5(uuid.UUID(UPGRADE_CODE), name)).upper() + "}"


def create_database(path):
    # Set the database string pool independently of the build host's ANSI locale.
    codepage = path.with_suffix(".idt")
    codepage.write_bytes(b"\r\n\r\n936\t_ForceCodepage\r\n")
    api = ctypes.windll.msi
    handle = ctypes.c_uint()

    def check(result):
        if result:
            raise ctypes.WinError(result)

    check(api.MsiOpenDatabaseW(str(path), msi.MSIDBOPEN_CREATE, ctypes.byref(handle)))
    try:
        check(api.MsiDatabaseImportW(handle, str(path.parent), codepage.name))
        check(api.MsiDatabaseCommit(handle))
    finally:
        api.MsiCloseHandle(handle)
    return msi.OpenDatabase(str(path), msi.MSIDBOPEN_TRANSACT)


def metadata(db):
    for table in schema.tables:
        table.create(db)
    add_data(db, "_Validation", schema._Validation_records)
    info = db.GetSummaryInformation(12)
    info.SetProperty(msi.PID_CODEPAGE, 936)
    info.SetProperty(msi.PID_TITLE, "Installation Database")
    info.SetProperty(msi.PID_SUBJECT, "AI Network Manager")
    info.SetProperty(msi.PID_AUTHOR, PUBLISHER)
    info.SetProperty(msi.PID_TEMPLATE, "x64;2052")
    info.SetProperty(msi.PID_REVNUMBER, msi.gen_uuid())
    info.SetProperty(msi.PID_PAGECOUNT, 500)
    info.SetProperty(msi.PID_WORDCOUNT, 10)  # compressed + no elevated privileges
    info.Persist()
    add_data(db, "Property", [
        ("ProductCode", guid("product:" + __version__)), ("UpgradeCode", UPGRADE_CODE),
        ("ProductName", APP_NAME), ("ProductVersion", __version__),
        ("Manufacturer", PUBLISHER), ("ProductLanguage", "2052"),
        ("SecureCustomProperties", "OLDERPRODUCTS;NEWERPRODUCTS;LEGACYPRODUCTS;INSTALLDIR;AINETOWNER"),
        ("ARPNOMODIFY", "1"), ("ARPPRODUCTICON", ICON), ("DefaultUIFont", "Body"),
        ("MSIDISABLERMRESTART", "1"),
    ])
    add_data(db, "Upgrade", [
        (UPGRADE_CODE, None, __version__, None, 0, None, "OLDERPRODUCTS"),
        (UPGRADE_CODE, __version__, None, None, 2, None, "NEWERPRODUCTS"),
        (LEGACY_UPGRADE_CODE, "0.0.0", None, None, 2, None, "LEGACYPRODUCTS"),
    ])
    # Registry-key components don't retain the resolved directory for subsequent
    # MSI sessions. Keep its owner and absolute path together in the user's hive.
    for name, prop, value in (("InstallDir", "INSTALLDIR", "[INSTALLDIR]"),
                              ("Owner", "AINETOWNER", "[ProductCode]")):
        add_data(db, "Registry", [(name, 1, INSTALLER_KEY, name, value, "INSTALLDIR")])
        # Read a raw string in the x64 registry view, even if the folder is missing.
        add_data(db, "RegLocator", [(name, 1, INSTALLER_KEY, name, 16 | 2)])
        add_data(db, "AppSearch", [(prop, name)])
    add_data(db, "LaunchCondition", [
        ("Installed OR NOT LEGACYPRODUCTS",
         "检测到旧系列安装包。请退出程序并在 Windows 设置中卸载旧版后再安装。卸载会保留用户数据。"),
        ("Installed OR NOT NEWERPRODUCTS", "已安装更高版本。"),
        ("Installed OR (VersionNT64 AND NOT ALLUSERS)", "仅支持在 64 位 Windows 上为当前用户安装。"),
        ("NOT Installed OR (INSTALLDIR AND AINETOWNER = ProductCode)",
         "无法确认本版本的安装目录，已停止操作。请检查当前用户的安装记录。"),
        ("NOT OLDERPRODUCTS OR (INSTALLDIR AND AINETOWNER AND OLDERPRODUCTS ~>< AINETOWNER)",
         "无法确认旧版本的安装目录，已停止升级。请退出程序并在 Windows 设置中卸载旧版后再安装。"),
    ])
    add_data(db, "Feature", [("Main", None, APP_NAME, None, 0, 1, "INSTALLDIR", 0)])


def interface(db):
    add_data(db, "TextStyle", [
        ("Body", "Microsoft YaHei UI", 9, None, 0),
        ("Heading", "Microsoft YaHei UI", 13, None, 1),
    ])
    add_data(db, "Directory", [
        ("TARGETDIR", None, "SourceDir"), ("LocalAppDataFolder", "TARGETDIR", "."),
        ("UserPrograms", "LocalAppDataFolder", "Programs"),
        ("INSTALLDIR", "UserPrograms", "AINETMGR|AI Network Manager"),
        ("ProgramMenuFolder", "TARGETDIR", "."),
        ("DesktopFolder", "TARGETDIR", "."),
    ])
    for name, action in (("Welcome", "安装"), ("Maintenance", "卸载")):
        dlg = msi.Dialog(db, name, 50, 50, 340, 164, 3, "[ProductName] 安装程序",
                         "Cancel" if name == "Maintenance" else "Go", "Cancel", "Cancel")
        dlg.text("Heading", 16, 14, 310, 24, 3, r"{\Heading}" + action + " [ProductName] [ProductVersion]")
        info = ("将移除下列目录中的程序文件，保留用户数据。" if name == "Maintenance"
                else "仅为当前用户安装，创建桌面和开始菜单快捷方式。\r\n升级沿用原目录。")
        dlg.text("Info", 16, 43, 310, 28, 3, info + "请先退出正在运行的程序。")
        dlg.text("Path", 16, 72, 310, 42, 3, "[INSTALLDIR]")
        dlg.line("Line", 0, 120, 340, 1)
        button = dlg.pushbutton("Go", 180, 132, 67, 20, 3, action, "Cancel")
        if name == "Maintenance":
            button.event("[REMOVE]", "ALL", "1", 1)
        button.event("EndDialog", "Return", "1", 2)
        dlg.pushbutton("Cancel", 256, 132, 67, 20, 3, "取消", "Go").event("EndDialog", "Exit")
    progress = msi.Dialog(db, "Progress", 50, 50, 340, 106, 1, "[ProductName]", "Status", None, None)
    progress.text("Status", 16, 18, 310, 26, 3, "正在处理文件，请稍候…")
    progress.control("Bar", "ProgressBar", 16, 56, 308, 12, 65537, None, None, None, None).mapping(
        "SetProgress", "Progress")
    for name, message in (("ExitDialog", "操作已完成。"), ("FatalError", "操作失败，请检查安装日志。"),
                          ("UserExit", "操作已取消。")):
        dlg = msi.Dialog(db, name, 50, 50, 340, 106, 3, "[ProductName]", "Done", "Done", "Done")
        dlg.text("Result", 16, 18, 308, 30, 3, message)
        dlg.pushbutton("Done", 256, 68, 67, 20, 3, "关闭", "Done").event("EndDialog", "Return")

    for table in sequence.tables:
        rows = list(getattr(sequence, table))
        if table.startswith("Install"):
            # Resolve upgrades first. A fresh install must ignore stale registry values.
            msi.change_sequence(rows, "AppSearch", 400, "Installed OR OLDERPRODUCTS")
            msi.change_sequence(rows, "LaunchConditions", 450)
        if table == "InstallExecuteSequence":
            # Remove the old release inside the rollback transaction.
            msi.change_sequence(rows, "RemoveExistingProducts", 1510)
        if table == "InstallUISequence":
            rows.extend([("Welcome", "NOT Installed", 1100),
                         ("Maintenance", "Installed AND NOT REMOVE AND NOT REINSTALL", 1110),
                         ("Progress", None, 1250)])
        add_data(db, table, rows)


def payload(db, source, work):
    # Reuse the EXE's exact icon. Standalone builds render it in temporary storage.
    assets = os.environ.get("AINET_BUILD")
    if assets:
        icon_path = Path(assets) / ICON
    else:
        from packaging_support import icon
        icon(work)
        icon_path = work / ICON
    add_data(db, "Icon", [(ICON, msi.Binary(str(icon_path)))])

    # Cabinet member identifiers are ASCII. Preserve actual long names in MSI.
    cabinet = []
    directories = {Path("."): "INSTALLDIR"}
    files = []
    for entry in sorted(source.rglob("*")):
        if entry.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError(f"Unexpected reparse point: {entry}")
        entry.name.encode("cp936")
        relative = entry.relative_to(source)
        parent = directories[relative.parent]
        if entry.is_dir():
            key = f"D{len(directories):07d}"
            add_data(db, "Directory", [(key, parent, key + "|" + entry.name)])
            directories[relative] = key
            continue
        if not entry.is_file():
            raise ValueError(f"Unexpected entry: {entry}")
        index = len(files) + 1
        key = f"F{index:07d}"
        # FCI uses narrow paths. Stage copies to support non-ASCII source paths.
        shutil.copyfile(entry, work / key)
        cabinet.append((key, key))
        files.append((key, parent, key + "|" + entry.name, entry.stat().st_size,
                      None, None, 512, index))
        if relative == Path(EXE):
            add_data(db, "Shortcut", [
                (name, folder, "AINETMGR|" + APP_NAME, parent, "[#" + key + "]",
                 None, APP_NAME, None, ICON, 0, 1, "INSTALLDIR")
                for name, folder in (("StartMenu", "ProgramMenuFolder"), ("Desktop", "DesktopFolder"))
            ])
    for relative, component in directories.items():
        # Per-user components use an HKCU key path, isolated from application settings.
        identity = guid("directory:" + relative.as_posix().casefold())
        add_data(db, "Component", [(component, identity, component, 256 | 4, None, component)])
        add_data(db, "Registry", [(component, 1, INSTALLER_KEY,
                                   identity, "[ProductVersion]", component)])
        add_data(db, "FeatureComponents", [("Main", component)])
        # Only remove empty package directories. Never glob user files.
        add_data(db, "RemoveFile", [(component, component, None, component, 2)])
    add_data(db, "File", files)
    with chdir(work):
        msi.FCICreate("payload.cab", cabinet)
    add_data(db, "Media", [(1, len(files), None, "#payload.cab", None, None)])
    msi.add_stream(db, "payload.cab", str(work / "payload.cab"))


def build(source, output):
    source = source.resolve(strict=True)
    if not (source / EXE).is_file() or not (source / "_internal").is_dir():
        raise ValueError("Expected the complete AI网络管理 onedir")
    if not output.is_absolute() or output.suffix.lower() != ".msi" or output.resolve().is_relative_to(source):
        raise ValueError("Use an absolute .msi path outside the input directory")
    if output.exists():
        raise FileExistsError(output)
    with TemporaryDirectory(prefix="AINetMSI-", dir=output.parent) as temp:
        work = Path(temp)
        package = work / "setup.msi"
        db = create_database(package)
        try:
            metadata(db)
            interface(db)
            payload(db, source, work)
            db.Commit()
        finally:
            db.Close()
        package.rename(output)  # Windows refuses to replace an existing output.


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.source, args.output)
    print(f"{APP_NAME} {__version__} x64: {args.output}")
