from __future__ import annotations

import io
import json
import sqlite3
import tempfile
import zipfile
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.conf import settings as django_settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from . import backup, selfheal
from .models import (
    AppSettings,
    Customer,
    InstallmentAllocation,
    Payment,
    PosDevice,
    Sale,
    Seller,
)
from .services import create_sale

SAMPLE_SNAPSHOT = {
    "ok": False,
    "generated_at": "2026-12-02 10:00",
    "database": {
        "path": r"C:\Users\Ali\AppData\Local\Hesabdar\hesabdar.sqlite3",
        "integrity": "ok",
        "foreign_key_issues": 0,
    },
    "migrations": [],
    "backups": {},
    "media": {},
    "accounts": {
        "ok": False,
        "mismatched": [
            {"sale": 7, "customer": "خانم احمدی", "sum": "1000", "expected": "2000"}
        ],
    },
    "settings": {},
    "ai": {},
    "log": "",
    "issues": [
        {"kind": "accounts", "title": "ناسازگاری جمع اقساط", "detail": "1 فروش"}
    ],
}


def _dump(value) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


class MaskedSnapshotTests(SimpleTestCase):
    def test_database_path_is_replaced_with_placeholder(self):
        masked = selfheal.masked_snapshot(SAMPLE_SNAPSHOT)
        self.assertEqual(
            masked["database"]["path"], "<پوشه‌داده>/hesabdar.sqlite3"
        )
        self.assertNotIn("Ali", _dump(masked))
        self.assertNotIn("AppData", _dump(masked))

    def test_customer_names_are_replaced_with_sale_number(self):
        masked = selfheal.masked_snapshot(SAMPLE_SNAPSHOT)
        self.assertNotIn("احمدی", _dump(masked))
        self.assertEqual(
            masked["accounts"]["mismatched"][0]["customer"], "مشتری #7"
        )
        # تصویر اصلی باید دست‌نخورده بماند (صفحه وضعیت همان را نشان می‌دهد).
        self.assertEqual(
            SAMPLE_SNAPSHOT["accounts"]["mismatched"][0]["customer"],
            "خانم احمدی",
        )

    def test_masked_snapshot_tolerates_missing_sections(self):
        masked = selfheal.masked_snapshot({"ok": True})
        self.assertEqual(masked, {"ok": True})
        self.assertEqual(selfheal.masked_snapshot({}), {})


class ChatMaskingTests(SimpleTestCase):
    def test_chat_sends_masked_snapshot_and_returns_the_real_one(self):
        profile = SimpleNamespace(api_key="sk-test", model="gpt-test", extra_prompt="")
        captured = {}

        def fake_chat(profile_arg, messages, model=None):
            captured["payload"] = _dump(messages)
            return SimpleNamespace(
                text='{"reply": "همه چیز سالم است", "actions": ["integrity_check"]}'
            )

        with patch.object(
            selfheal, "health_snapshot", return_value=SAMPLE_SNAPSHOT
        ), patch.object(selfheal.ai, "chat", side_effect=fake_chat):
            result = selfheal.chat(profile, "وضعیت چطور است؟")

        self.assertNotIn("احمدی", captured["payload"])
        self.assertNotIn("AppData", captured["payload"])
        self.assertIn("مشتری #7", captured["payload"])
        self.assertEqual(result["reply"], "همه چیز سالم است")
        self.assertEqual(result["actions"], ["integrity_check"])
        # UI نسخهٔ کامل و واقعی را برای نمایش می‌گیرد.
        self.assertIn(
            "احمدی", result["snapshot"]["accounts"]["mismatched"][0]["customer"]
        )


class _RestoreFixture(SimpleTestCase):
    def _make_db(self, path: Path, value: str) -> Path:
        conn = sqlite3.connect(path)
        conn.execute("CREATE TABLE marker (value text)")
        conn.execute("INSERT INTO marker (value) VALUES (?)", (value,))
        conn.commit()
        conn.close()
        return path

    def _archive(self, db_path: Path) -> bytes:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.write(db_path, "db.sqlite3")
            archive.writestr("media/new-receipt.txt", "ok")
        return buffer.getvalue()

    def _pending_token(self, payload: bytes) -> str:
        token, summary = backup.save_pending_restore(
            SimpleUploadedFile("backup.zip", payload)
        )
        self.assertTrue(summary["healthy"])
        return token

    def _marker(self) -> str:
        conn = sqlite3.connect(self.db_path)
        try:
            return conn.execute("SELECT value FROM marker").fetchone()[0]
        finally:
            conn.close()


class RestoreMigrationTests(_RestoreFixture):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db_path = self.root / "live.sqlite3"
        self._make_db(self.db_path, "old")
        self.media = self.root / "media"
        self.media.mkdir()
        (self.media / "stale-photo.txt").write_text("old", encoding="utf-8")
        self.original_name = django_settings.DATABASES["default"]["NAME"]
        django_settings.DATABASES["default"]["NAME"] = str(self.db_path)
        self.override = override_settings(MEDIA_ROOT=self.media, DATA_DIR=self.root)
        self.override.enable()

    def tearDown(self):
        self.override.disable()
        django_settings.DATABASES["default"]["NAME"] = self.original_name
        self.temp.cleanup()

    def test_restore_reports_applied_migrations(self):
        source = self.root / "incoming.sqlite3"
        self._make_db(source, "restored")
        token = self._pending_token(self._archive(source))
        with patch.object(
            backup, "apply_pending_migrations", return_value=["ledger.0012_selfheal"]
        ):
            result = backup.apply_pending_restore(token)
        self.assertEqual(result["migrations"], ["ledger.0012_selfheal"])
        self.assertEqual(result["migration_error"], "")
        self.assertEqual(self._marker(), "restored")
        self.assertTrue(result["safety_backup"]["name"].startswith("hesabdar-backup-"))

    def test_restore_succeeds_and_reports_when_migrations_fail(self):
        source = self.root / "incoming.sqlite3"
        self._make_db(source, "restored")
        payload = self._archive(source)
        message = "ستون جدید لازم است؛ مهاجرت اجرا نشد."
        with patch.object(
            backup, "apply_pending_migrations", side_effect=RuntimeError(message)
        ):
            result = backup.restore_backup(
                SimpleUploadedFile("backup.zip", payload)
            )
        # بازیابی نباید «ناموفق» شود؛ دیتابیس سالم برگشته و فقط مهاجرت گزارش می‌شود.
        self.assertEqual(self._marker(), "restored")
        self.assertEqual(result["migrations"], [])
        self.assertIn(message, result["migration_error"])
        self.assertFalse(
            list((self.root / "backups").glob(".pending-restore-*.zip")),
            "فایل موقت بازیابی بعد از تعویض دیتابیس باید پاک شود.",
        )

    def test_restore_replaces_old_media_files_completely(self):
        source = self.root / "incoming.sqlite3"
        self._make_db(source, "restored")
        token = self._pending_token(self._archive(source))
        with patch.object(backup, "apply_pending_migrations", return_value=[]):
            backup.apply_pending_restore(token)
        self.assertFalse((self.media / "stale-photo.txt").exists())
        self.assertTrue((self.media / "new-receipt.txt").exists())


class SelfHealActionTests(SimpleTestCase):
    def test_mutating_action_takes_safety_backup_and_audits(self):
        with patch.object(
            selfheal.backup, "create_backup", return_value={"name": "pre-heal-test.zip"}
        ) as made, patch.object(
            selfheal.backup,
            "repair_backup_files",
            return_value={"parked": 2, "removed_pending": 1},
        ), patch.object(selfheal, "audit") as audited:
            outcome = selfheal.run_action("repair_backups")
        made.assert_called_once_with("pre-heal")
        self.assertEqual(outcome["action"], "repair_backups")
        self.assertEqual(outcome["safety_backup"], "pre-heal-test.zip")
        self.assertIn("2", outcome["summary"])
        audited.assert_called_once()
        self.assertEqual(
            audited.call_args.args[:3], ("selfheal", "", "repair_backups")
        )

    def test_read_only_action_skips_safety_backup(self):
        with patch.object(selfheal.backup, "create_backup") as made, patch.object(
            selfheal,
            "_database_status",
            return_value={"integrity": "ok", "foreign_key_issues": 0},
        ), patch.object(selfheal, "audit") as audited:
            outcome = selfheal.run_action("integrity_check")
        made.assert_not_called()
        self.assertIsNone(outcome["safety_backup"])
        self.assertIn("ok", outcome["summary"])
        audited.assert_called_once()

    def test_safety_backup_action_returns_the_new_backup(self):
        with patch.object(
            selfheal.backup, "create_backup", return_value={"name": "manual-now.zip"}
        ) as made, patch.object(selfheal, "audit"):
            outcome = selfheal.run_action("safety_backup")
        made.assert_called_once_with("manual")
        self.assertIn("manual-now.zip", outcome["summary"])

    def test_run_migrations_reports_when_nothing_is_pending(self):
        with patch.object(
            selfheal, "apply_pending_migrations", return_value=[]
        ), patch.object(
            selfheal.backup, "create_backup", return_value={"name": "pre-heal-test.zip"}
        ), patch.object(selfheal, "audit"):
            outcome = selfheal.run_action("run_migrations")
        self.assertIn("نبود", outcome["summary"])

    def test_unknown_action_is_rejected(self):
        with self.assertRaises(selfheal.SelfHealError):
            selfheal.run_action("drop_database")

    def test_action_list_only_exposes_whitelisted_tools(self):
        names = [spec["key"] for spec in selfheal.available_actions()]
        self.assertEqual(sorted(names), sorted(selfheal.ACTIONS))
        self.assertIn("run_migrations", names)
        self.assertIn("cleanup_orphan_media", names)


class SelfHealDatabaseTests(TestCase):
    def setUp(self):
        self.settings_obj = AppSettings.load()
        self.settings_obj.commission_normal = Decimal("1.00")
        self.settings_obj.commission_self = Decimal("3.00")
        self.settings_obj.commission_mode = AppSettings.CommissionMode.REPLACE
        self.settings_obj.commission_base = AppSettings.CommissionBase.TOTAL
        self.settings_obj.commission_mode_confirmed = True
        self.settings_obj.save()
        self.customer = Customer.objects.create(name="خانم احمدی")
        self.seller = Seller.objects.create(name="خودم", is_self=True)
        self.pos = PosDevice.objects.create(name="پوز ملت")

    def _installment_sale(self, total="10000000", count=3, down="0") -> Sale:
        return create_sale(
            {
                "customer": self.customer,
                "seller": self.seller,
                "product_name": "یخچال آزمایشی",
                "model": "مدل تست",
                "total_amount": Decimal(total),
                "store_profit_percent": Decimal("12"),
                "sale_datetime": timezone.now(),
                "payment_type": Sale.PaymentType.INSTALLMENT,
                "status": Sale.Status.ACTIVE,
                "down_payment": Decimal(down),
                "installment_count": count,
            }
        )

    def _run(self, name: str) -> dict:
        with patch.object(
            selfheal.backup, "create_backup", return_value={"name": "pre-heal-test.zip"}
        ) as made, patch.object(selfheal, "audit"):
            outcome = selfheal.run_action(name)
        made.assert_called_once_with("pre-heal")
        return outcome

    def test_fix_installment_totals_balances_last_installment(self):
        sale = self._installment_sale()
        last = sale.installments.order_by("number").last()
        last.amount = last.amount - Decimal("1000.00")
        last.save(update_fields=["amount", "updated_at"])

        outcome = self._run("fix_installment_totals")

        total = sum(
            (item.amount for item in sale.installments.all()), Decimal("0.00")
        )
        self.assertEqual(total, sale.total_amount - sale.down_payment)
        self.assertIn("1 فروش", outcome["summary"])

    def test_fix_payment_allocations_releases_excess(self):
        sale = self._installment_sale()
        first = sale.installments.order_by("number").first()
        payment = Payment.objects.create(
            customer=self.customer,
            sale=sale,
            amount=Decimal("1000.00"),
            paid_at=timezone.now(),
            method=Payment.Method.CASH,
        )
        InstallmentAllocation.objects.create(
            payment=payment, installment=first, amount=Decimal("1500.00")
        )

        outcome = self._run("fix_payment_allocations")

        payment.refresh_from_db()
        self.assertEqual(payment.allocated_amount, Decimal("1000.00"))
        self.assertIn("1 پرداخت", outcome["summary"])

    def test_rebuild_settings_restores_missing_values(self):
        obj = AppSettings.load()
        obj.store_name = " "
        obj.save()

        outcome = self._run("rebuild_settings")

        obj = AppSettings.load()
        self.assertTrue(obj.store_name.strip())
        self.assertIsNotNone(obj.commission_normal)
        self.assertIn("store_name", outcome["summary"])

    def test_account_status_detects_mismatch_and_passes_hidden_name_to_ui(self):
        sale = self._installment_sale()
        last = sale.installments.order_by("number").last()
        last.amount = last.amount - Decimal("500.00")
        last.save(update_fields=["amount", "updated_at"])

        snapshot = selfheal.health_snapshot()
        mismatched = snapshot["accounts"]["mismatched"]
        self.assertEqual(len(mismatched), 1)
        self.assertEqual(mismatched[0]["customer"], "خانم احمدی")
        # فقط نسخهٔ ارسالی به AI ماسک می‌شود.
        masked = selfheal.masked_snapshot(snapshot)
        self.assertNotIn("احمدی", _dump(masked))
        self.assertEqual(masked["accounts"]["mismatched"][0]["customer"], f"مشتری #{sale.pk}")
