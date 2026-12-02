from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path

from django.conf import settings as django_settings
from django.test import SimpleTestCase, override_settings

from .backup import (
    AUTO_KEEP,
    backup_status,
    create_backup,
    ensure_daily_backup,
    list_backups,
)


class BackupAutomationTests(SimpleTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db_path = self.root / "source.sqlite3"
        conn = sqlite3.connect(self.db_path)
        conn.execute("CREATE TABLE ledger_aiprofile (id integer primary key, api_key text)")
        conn.execute("INSERT INTO ledger_aiprofile (api_key) VALUES ('sk-test-secret')")
        conn.commit()
        conn.close()
        self.media = self.root / "media"
        (self.media / "ledger").mkdir(parents=True)
        (self.media / "ledger" / "receipt.jpg").write_bytes(b"image")
        self.original_name = django_settings.DATABASES["default"]["NAME"]
        django_settings.DATABASES["default"]["NAME"] = str(self.db_path)
        self.override = override_settings(MEDIA_ROOT=self.media, DATA_DIR=self.root)
        self.override.enable()

    def tearDown(self):
        self.override.disable()
        django_settings.DATABASES["default"]["NAME"] = self.original_name
        self.temp.cleanup()

    def test_backup_is_created_and_status_is_healthy(self):
        info = create_backup("manual")
        self.assertTrue(info["healthy"])
        self.assertTrue(Path(info["path"]).exists())
        status = backup_status()
        self.assertFalse(status["warning"])
        self.assertEqual(status["latest"]["name"], info["name"])
        self.assertGreaterEqual(info["media_files"], 1)

    def test_daily_backup_runs_only_once_per_day(self):
        first = ensure_daily_backup()
        self.assertIsNotNone(first)
        self.assertIsNone(ensure_daily_backup())
        self.assertEqual(len(list_backups(reason="auto")), 1)

    def test_manual_backups_are_preserved_and_automatic_ones_are_retained(self):
        create_backup("manual")
        for _ in range(AUTO_KEEP + 2):
            create_backup("auto")
        autos = list_backups(reason="auto")
        manuals = list_backups(reason="manual")
        self.assertEqual(len(autos), AUTO_KEEP)
        self.assertEqual(len(manuals), 1)
        self.assertTrue(all(item["healthy"] for item in autos + manuals))
