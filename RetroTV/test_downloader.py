"""Run with python -m unittest discover -s RetroTV."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from generate_db import DB_ID, DB_URL, generate, publish
from install import MAIN, START_COMMAND, configure_card, core_setting, startup
from package_release import HERE, release_files


class DownloaderTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.card = Path(directory.name)
        self.archive = self.card / "RetroTV-mister.zip"
        # Exercise the real release layout with inert stand-ins for every file.
        with ZipFile(self.archive, "w") as bundle:
            for _, name in release_files(None, None, None, Path("."), Path(".")):
                bundle.writestr(name, name.encode())

    def test_database(self):
        db = generate(self.archive, "retrotv-v0.2.0")
        publish(db, self.card)
        with ZipFile(self.card / "db.json.zip") as bundle:
            self.assertEqual(bundle.read("db.json"), (self.card / "db.json").read_bytes())
            self.assertEqual(json.loads(bundle.read("db.json")), db)
        self.assertEqual((HERE.parent / "downloader_retrotv.ini").read_text().splitlines(),
                         [f"[{DB_ID}]", f"db_url = {DB_URL}"])
        archive = db["archives"]["retrotv"]
        asset = archive["archive_file"]
        self.assertIn("/download/retrotv-v0.2.0/RetroTV-mister.zip", asset["url"])
        self.assertEqual(asset["hash"], hashlib.md5(self.archive.read_bytes()).hexdigest())
        summary = archive["summary_inline"]
        for dest, entry in summary["files"].items():
            self.assertFalse(dest.startswith("linux/"))
            self.assertNotIn(dest, ("MiSTer", "MiSTer.ini", "menu.rbf"))
            data = ("payload/" + dest).encode()
            self.assertEqual(entry["arc_at"], data.decode())
            self.assertEqual(entry["size"], len(data))
            self.assertEqual(entry["hash"], hashlib.md5(data).hexdigest())
            if dest.startswith("games/RetroTV/channels/"):
                self.assertFalse(entry["overwrite"])
        self.assertIn("Scripts/.config/retrotv/assets", summary["folders"])
        self.assertIn("Scripts/.config/retrotv/retrotv_overlay.so", summary["files"])
        self.assertIn("games/RetroTV/frames/sony-pvm-20l5-1080p.png", summary["files"])

    def test_bad_inputs(self):
        for tag in ("latest", "main", "v0.2.0?bad"):
            with self.assertRaises(ValueError):
                generate(self.archive, tag)
        with ZipFile(self.archive, "a") as bundle:
            bundle.writestr("payload/linux/user-startup.sh", "bad")
        with self.assertRaises(ValueError):
            generate(self.archive, "retrotv-v0.2.0")

    def test_setup(self):
        ini = self.card / "MiSTer.ini"
        boot = self.card / "linux/user-startup.sh"
        with self.assertRaises(ValueError):
            configure_card(self.card)
        self.assertFalse(ini.exists())
        (self.card / "MiSTer").touch()
        with ZipFile(self.archive) as bundle:
            for name in bundle.namelist():
                if name.startswith("payload/"):
                    path = self.card / name[8:]
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(bundle.read(name))
        original = b"[MiSTer]\r\nmain=custom\r\n[retrotv]\r\nMAIN=linux/retrotv-main\r\nfoo=1\r\n"
        ini.write_bytes(original)
        boot.parent.mkdir()
        previous = b"#!/bin/sh\necho hi\n" + START_COMMAND.replace(b"Scripts/.config/retrotv", b"linux") + b"\nexit 0\n"
        boot.write_bytes(previous)
        for _ in range(2):
            configure_card(self.card)
        self.assertEqual(ini.read_bytes(), original.replace(b"MAIN=linux/retrotv-main", MAIN))
        self.assertEqual(boot.read_bytes().count(b"retrotv-menu.sh"), 1)
        self.assertIn(START_COMMAND + b"\nexit 0", boot.read_bytes())
        self.assertCountEqual([p.read_bytes() for p in self.card.rglob("*.bak")], [original, previous])
        for _ in range(2):
            configure_card(self.card, remove=True)
        self.assertEqual(ini.read_bytes(), original.replace(b"MAIN=linux/retrotv-main\r\n", b""))
        self.assertEqual(boot.read_bytes(), b"#!/bin/sh\necho hi\nexit 0\n")
        self.assertEqual(len(list(self.card.rglob("*.bak"))), 4)

    def test_guarded_upgrade(self):
        old = START_COMMAND.replace(b"Scripts/.config/retrotv", b"linux")
        base = b"#!/bin/bash\necho unrelated\n"
        previous = (base + b"# RetroTV Escape returns to the main menu\n"
                    b'if ! ps | grep -q "[r]etrotv-menu.sh"; then\n    ' + old + b"\nfi\n")
        result = startup(previous, False)
        self.assertEqual(result, startup(base, False))
        self.assertEqual(startup(result, True), base)

    def test_missing_configs(self):
        for name in ("MiSTer", "MiSTer_RetroTV", "_Other/.retrotv/RetroTV.rbf",
                     "_Other/RetroTV.mgl", "Scripts/.config/retrotv/retrotv-menu.sh"):
            path = self.card / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        configure_card(self.card)
        configure_card(self.card)
        self.assertFalse(list(self.card.rglob("*.bak")))
        self.assertEqual((self.card / "MiSTer.ini").read_bytes(), b"[RetroTV]\n" + MAIN + b"\n")
        self.assertEqual((self.card / "linux/user-startup.sh").read_bytes().count(START_COMMAND), 1)

    def test_fresh_and_partial(self):
        for data in (b"", b"[Other]", b"[RetroTV]\n[Other]", b"\xef\xbb\xbf[RetroTV]",
                     b"[RetroTV]\nmain=a\nmain=b\n[Other]\nmain=c"):
            result = core_setting(data, False)
            self.assertEqual(result.count(MAIN), 1)
            self.assertEqual(core_setting(result, False), result)
        self.assertEqual(startup(b"", False).count(START_COMMAND), 1)
        self.assertEqual(startup(START_COMMAND + b"\n" + START_COMMAND, False).count(START_COMMAND), 1)
