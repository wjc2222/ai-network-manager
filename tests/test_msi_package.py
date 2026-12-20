"""Inspect MSI tables and extract the embedded CAB without installing anything."""
import ctypes
import hashlib
import os
import struct
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

SUPPORTED = sys.platform == "win32" and (3, 11) <= sys.version_info[:2] < (3, 13)
if SUPPORTED:
    from windows_build import build_msi as builder


def extract_stream(package, query, dest):
    api = ctypes.windll.msi
    db, view, row = ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint()

    def check(code):
        if code:
            raise ctypes.WinError(code)

    try:
        check(api.MsiOpenDatabaseW(str(package), None, ctypes.byref(db)))
        check(api.MsiDatabaseOpenViewW(db, query, ctypes.byref(view)))
        check(api.MsiViewExecute(view, 0))
        check(api.MsiViewFetch(view, ctypes.byref(row)))
        buf = ctypes.create_string_buffer(1024 * 1024)
        with dest.open("xb") as output:
            while True:
                count = ctypes.c_uint(len(buf))
                check(api.MsiRecordReadStream(row, 1, buf, ctypes.byref(count)))
                if not count.value:
                    break
                output.write(buf.raw[:count.value])
    finally:
        for handle in row, view, db:
            if handle.value:
                api.MsiCloseHandle(handle)


def extract_cab(package, work):
    extract_stream(package, "SELECT `Data` FROM `_Streams` WHERE `Name`='payload.cab'", work / "content.cab")
    dest = work / "unpacked"
    dest.mkdir()
    subprocess.run(["expand.exe", "content.cab", "-F:*", "unpacked"], cwd=work,
                   capture_output=True, check=True)
    return dest


def rows(db, table, fields):
    view = db.OpenView(f"SELECT {fields} FROM `{table}`")
    try:
        view.Execute(None)
        result = []
        while record := view.Fetch():
            result.append(tuple(record.GetString(i + 1) for i in range(record.GetFieldCount())))
        return result
    finally:
        view.Close()


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


@unittest.skipUnless(SUPPORTED, "requires CPython 3.11 or 3.12 on Windows")
class MsiPackage(unittest.TestCase):
    def test_package(self):
        with TemporaryDirectory() as temp:
            work = Path(temp)
            source = work / "目录 含空格"
            internal = source / "_internal" / "测试"
            internal.mkdir(parents=True)
            (source / builder.EXE).write_bytes(b"stub")
            (source / "LICENSE").write_bytes((Path(__file__).resolve().parents[1] / "LICENSE").read_bytes())
            (internal / "第三方许可说明.txt").write_bytes(b"text")
            (internal / "library.pyd").write_bytes(b"library")
            package = work / "安装包.msi"
            with patch.dict(os.environ, AINET_BUILD=""):
                builder.build(source, package)
            with self.assertRaises(FileExistsError):
                builder.build(source, package)
            with self.assertRaises(ValueError):
                builder.build(source, source / "unsafe.msi")
            self.check_package(source, package, work)

            # A release build must use the same ICO that was supplied to PyInstaller.
            release = work / "release.msi"
            with patch.dict(os.environ, AINET_BUILD=str(work)), patch(
                    "packaging_support.icon", side_effect=AssertionError("unexpected redraw")):
                builder.build(source, release)
            extract_stream(release, "SELECT `Data` FROM `Icon`", work / "release.ico")
            self.assertEqual(digest(work / "brand.ico"), digest(work / "release.ico"))

    def check_package(self, source, package, work):
        db = builder.msi.OpenDatabase(str(package), builder.msi.MSIDBOPEN_READONLY)
        try:
            summary = db.GetSummaryInformation(0)
            self.assertEqual(summary.GetProperty(builder.msi.PID_TEMPLATE), b"x64;2052")
            self.assertEqual(summary.GetProperty(builder.msi.PID_WORDCOUNT), 10)
            del summary
            props = dict(rows(db, "Property", "`Property`,`Value`"))
            self.assertNotIn("ALLUSERS", props)
            self.assertEqual(props["ProductName"], builder.APP_NAME)
            self.assertEqual(props["ProductVersion"], builder.__version__)
            self.assertEqual(props["UpgradeCode"], builder.UPGRADE_CODE)
            self.assertEqual(props["Manufacturer"], builder.PUBLISHER)
            self.assertIn("LEGACYPRODUCTS", props["SecureCustomProperties"].split(";"))
            self.assertNotEqual(builder.UPGRADE_CODE, builder.LEGACY_UPGRADE_CODE)
            self.assertCountEqual(rows(db, "Upgrade", "UpgradeCode,Attributes,ActionProperty"), [
                (builder.UPGRADE_CODE, "0", "OLDERPRODUCTS"),
                (builder.UPGRADE_CODE, "2", "NEWERPRODUCTS"),
                (builder.LEGACY_UPGRADE_CODE, "2", "LEGACYPRODUCTS"),
            ])
            self.assertIn("Installed OR NOT LEGACYPRODUCTS",
                          dict(rows(db, "LaunchCondition", "`Condition`,Description")))
            self.assertEqual(rows(db, "Media", "Cabinet"), [("#payload.cab",)])
            self.assertEqual(rows(db, "CustomAction", "Action"), [])
            self.check_location(db, props)
            self.assertEqual(rows(db, "Icon", "Name"), [(props["ARPPRODUCTICON"],)])
            text = {(dialog, control): value for dialog, control, value in
                    rows(db, "Control", "Dialog_,Control,`Text`")}
            self.assertIn("桌面", text["Welcome", "Info"])
            shortcuts = rows(db, "Shortcut", "Directory_,Target,Icon_,IconIndex,Component_,WkDir")
            self.assertCountEqual([r[0] for r in shortcuts], ["ProgramMenuFolder", "DesktopFolder"])
            actions = dict(rows(db, "InstallExecuteSequence", "Action,`Sequence`"))
            self.assertLess(int(actions["RemoveShortcuts"]), int(actions["CreateShortcuts"]))
            folders = {key: (parent, name.split("|")[-1]) for key, parent, name in
                       rows(db, "Directory", "Directory,Directory_Parent,DefaultDir")}
            self.assertEqual(folders["INSTALLDIR"], ("UserPrograms", "AI Network Manager"))
            self.assertEqual(folders["UserPrograms"], ("LocalAppDataFolder", "Programs"))
            mapping = {}
            for key, folder, name in rows(db, "File", "File,Component_,FileName"):
                path = Path(name.split("|")[-1])
                while folder != "INSTALLDIR":
                    folder, name = folders[folder]
                    path = name / path
                mapping[key] = path
            exe_key, = [key for key, path in mapping.items() if path == Path(builder.EXE)]
            for folder, target, icon, index, component, cwd in shortcuts:
                self.assertEqual(folders[folder], ("TARGETDIR", "."))
                self.assertEqual((icon, index), (props["ARPPRODUCTICON"], "0"))
                self.assertEqual((component, cwd), ("INSTALLDIR", "INSTALLDIR"))
                self.assertEqual(target, f"[#{exe_key}]")
        finally:
            db.Close()
        icon_file = work / "brand.ico"
        extract_stream(package, "SELECT `Data` FROM `Icon`", icon_file)
        data = icon_file.read_bytes()
        reserved, kind, count = struct.unpack_from("<HHH", data)
        self.assertEqual((reserved, kind), (0, 1))
        sizes = {data[6 + 16 * i] or 256 for i in range(count)}
        self.assertTrue({16, 32, 48, 256} <= sizes)
        dest = extract_cab(package, work)
        self.assertEqual(set(mapping), {p.name for p in dest.iterdir()})
        self.assertEqual(set(mapping.values()), {p.relative_to(source) for p in source.rglob("*") if p.is_file()})
        for key, path in mapping.items():
            self.assertEqual(digest(dest / key), digest(source / path), path)

    def check_location(self, db, props):
        # A later /x invocation has no INSTALLDIR argument. Check the complete
        # registry write/search chain for both silent and interactive maintenance.
        self.assertEqual(builder.INSTALLER_KEY, r"Software\AI Network Manager\AINetInstaller")
        registry = rows(db, "Registry", "Root,`Key`,Name,`Value`,Component_")
        locators = rows(db, "RegLocator", "Signature_,Root,`Key`,Name,`Type`")
        searches = dict(rows(db, "AppSearch", "`Property`,Signature_"))
        for prop, value in (("INSTALLDIR", "[INSTALLDIR]"), ("AINETOWNER", "[ProductCode]")):
            self.assertIn(prop, props["SecureCustomProperties"].split(";"))
            signature = searches[prop]
            self.assertIn((signature, "1", builder.INSTALLER_KEY, signature, "18"), locators)
            self.assertIn(("1", builder.INSTALLER_KEY, signature, value, "INSTALLDIR"), registry)
        for table in ("InstallUISequence", "InstallExecuteSequence"):
            actions = {name: (cond, int(order)) for name, cond, order in
                       rows(db, table, "Action,`Condition`,`Sequence`")}
            self.assertEqual(actions["AppSearch"][0], "Installed OR OLDERPRODUCTS")
            order = [actions[a][1] for a in ("FindRelatedProducts", "AppSearch",
                                              "LaunchConditions", "CostInitialize", "CostFinalize")]
            self.assertEqual(order, sorted(set(order)))
        conditions = dict(rows(db, "LaunchCondition", "`Condition`,Description"))
        self.assertIn("NOT Installed OR (INSTALLDIR AND AINETOWNER = ProductCode)", conditions)
        self.assertIn("NOT OLDERPRODUCTS OR (INSTALLDIR AND AINETOWNER AND OLDERPRODUCTS ~>< AINETOWNER)",
                      conditions)
