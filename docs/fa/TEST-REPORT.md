# گزارش تست‌های مالی

## اجرا

```
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe manage.py test ledger -v 1
```

نتیجهٔ آخرین اجرا: **۲۲۹ تست، همه OK** (شامل ۱۶ تست جدید در
`ledger/test_dual_mode.py`).

## ماتریس سناریوهای الزامی

| # | سناریو | تست | نتیجه |
| --- | --- | --- | --- |
| ۱ | همکار، روز عادی، ۸۰م → ۱٪ | `test_partner_normal_day_is_one_percent` | OK |
| ۲ | همکار، جمعه، ۸۰م → ۱٪ | `test_partner_on_friday_is_still_one_percent` | OK |
| ۳ | خودم، روز عادی، ۸۰م → ۱٪ | `test_me_normal_day_is_one_percent` | OK |
| ۴ | خودم، جمعه، ۸۰م → ۳٪ | `test_me_on_friday_is_three_percent` | OK |
| ۵ | فروش نقدی ۸۰م | `test_cash_sale_records_payment_but_owner_is_store` | OK |
| ۶ | فروش با چک | `test_cheque_sale_keeps_money_with_store` | OK |
| ۷ | پیش‌پرداخت + اقساط | `test_prepayment_and_installments` | OK |
| ۸ | تسویهٔ جزئی پورسانت | `test_partial_settlement_keeps_remainder` | OK |
| ۹ | تسویهٔ کامل | `test_full_settlement_marks_paid` | OK |
| ۱۰ | لغو/برگشت فاکتور و پورسانت | `test_returned_sale_cancels_commission` | OK |
| ۱۱ | تغییر نرخ فقط برای آینده | `test_rate_change_only_affects_future_sales` | OK |
| ۱۲ | جلوگیری از ثبت دوبارهٔ پورسانت | `test_second_payout_cannot_exceed_remaining` | OK |
| ۱۳ | مبلغ فروش ≠ درآمد فروشنده | `test_seller_dashboard_separates_turnover_from_income` | OK |
| ۱۴ | تغییر حالت بدون از دست رفتن داده | `test_mode_change_does_not_touch_sales` | OK |

## تست‌های تکمیلی

- `test_sale_snapshots_mode_and_invoice_number` — اسنپ‌شات حالت و شماره فاکتور.
- `test_mode_change_requires_confirmation_and_is_audited` — تیک تأیید + Audit Log.
- `test_edit_moves_self_sale_between_weekday_and_friday_rates` — ویرایش تاریخ، نرخ را درست بازمحاسبه می‌کند.
- `test_custom_friday_rate_is_used` — نرخ‌ها از تنظیمات خوانده می‌شوند، نه hardcode.

## تست‌های اصلاح‌شده

تست‌های قدیمی که «۳٪ در همهٔ روزها» را انتظار داشتند، با قاعدهٔ جدید
(۱٪ روز عادی، ۳٪ جمعه) هم‌راستا شدند؛ هیچ تستی حذف نشد.

## اجرای دستی روی داده واقعی

```
manage.py recalc_commissions --dry-run
```

پیش‌نمایش روی دیتابیس واقعی: ۳ فروش خودم (۱۴۰۵/۰۹/۰۳، ۱۴۰۵/۰۹/۱۲، ۱۴۰۵/۰۹/۱۴)
از ۳٪ به ۱٪ تغییر می‌کنند، چون روز فروش جمعه نبوده. این تغییر **اعمال نشده** و
منتظر تأیید کاربر است.
