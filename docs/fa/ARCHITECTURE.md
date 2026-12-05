# معماری حساب‌درای (نسخهٔ دوحالته)

## نمای کلی

```
Django 5.1 (تک‌کاربره، آفلاین)
├── ledger/            منطق دامنه: فروش، پرداخت، پورسانت، امانت، اقساط، اسناد
│   ├── models.py      مدل‌ها و قواعد غیرقابل‌تغییر هر رکورد
│   ├── services.py    تنها محل محاسبهٔ پول (Decimal) و ثبت تراکنشی
│   ├── forms.py       اعتبارسنجی ورودی، بدون محاسبهٔ مالی
│   ├── views.py       هماهنگی درخواست/پاسخ، بدون فرمول مالی
│   └── templates/     نمایش؛ هیچ محاسبهٔ قابل اتکایی در قالب نیست
├── config/            تنظیمات Django، مسیر داده‌های محلی
└── desktop.py         پوستهٔ WebView2 برای اجرای دسکتاپ
```

## لایه‌بندی

| لایه | مسئولیت | ممنوع |
| --- | --- | --- |
| `views.py` | دریافت ورودی، نمایش، پیام | محاسبهٔ مبلغ، تغییر مستقیم رکورد مالی |
| `services.py` | محاسبه، تراکنش اتمیک، Audit Log | کد HTML/قالب |
| `models.py` | ساختار داده و propertyهای محاسباتی ساده | فراخوانی سرویس‌های دیگر |
| `forms.py` | اعتبارسنجی شکل ورودی | تصمیم مالی |

هر عملیات مالی که چند رکورد را تغییر می‌دهد (`create_sale`, `create_payment`,
`deposit_cheque`, `record_commission_payout`, `change_sale_status`) در
`transaction.atomic()` اجرا می‌شود و پیش/پس از تغییر در `AuditLog` ثبت می‌گردد.

## قواعد ثابت معماری

1. **پول فقط با `Decimal`**: هیچ `float` در مسیر مالی نیست؛ گرد کردن با `ROUND_HALF_UP` و دو رقم اعشار.
2. **سند قطعی تغییر نمی‌کند**: نرخ، مبنا و مبلغ پورسانت *روی همان فروش* ذخیره می‌شوند
   (`commission_rate`, `commission_base_amount`, `commission_amount`, `commission_reason`,
   `operating_mode`). تغییر تنظیمات آینده این مقادیر را عوض نمی‌کند.
3. **مالک پول مشخص است**: هر مبلغ یا به فروش/پرداخت مشتری وصل است یا به حرکت حساب امانی؛
   مبلغ بی‌مالک ثبت نمی‌شود.
4. **تاریخ شمسی منبع تصمیم**: روز هفته برای قاعدهٔ پورسانت با `jdatetime` و تقویم شمسی
   محاسبه می‌شود (`ledger/jalali.py`).
5. **قفل دوره**: `PeriodLock` اجازه نمی‌دهد ماه تسویه‌شده بی‌صدا تغییر کند
   (`ensure_period_open`).
6. **پشتیبان پیش از تغییر ساختاری**: تغییر حالت کاری قبل از ذخیره یک پشتیبان کامل می‌سازد.

## جریان یک فروش

```
SaleForm → sale.service_data() → create_sale()
  ├── اعتبارسنجی طرح پرداخت (نقدی/چک/اقساط)
  ├── ساخت/یافتن مشتری و کالا
  ├── Sale.create(... operating_mode, commission_rate, commission_reason)
  ├── SaleItem ها
  ├── Payment برای پیش‌پرداخت/نقدی + allocate_payment
  ├── Cheque و Installment برای چک/اقساط
  ├── recalculate_commission(sale)   ← فقط Decimal
  └── audit("sale", ..., before, after)
```

## جدا کردن سه مفهوم

| مفهوم | محل | مثال |
| --- | --- | --- |
| محاسبهٔ پورسانت | `Sale.commission_amount` | ۸۰٬۰۰۰٬۰۰۰ × ۳٪ = ۲٬۴۰۰٬۰۰۰ |
| زمان استحقاق | `Sale.commission_due_date` | فروش آذر → پایان دی |
| زمان پرداخت واقعی | `CommissionPayoutLine` | تخصیص دریافت به همان فروش |

## مسیر داده

- دیتابیس واقعی: `<DATA_DIR>\hesabdar.sqlite3`
- عکس‌ها: `<DATA_DIR>\media\`
- پشتیبان: `<DATA_DIR>\backups\`
- لاگ: `<DATA_DIR>\hesabdar.log`

## توسعهٔ بعدی

- افزودن حالت‌های پرداخت جدید: فقط `Payment.Method` و مهاجرت.
- افزودن قاعدهٔ پورسانت جدید: `commission_rate` + `commission_rule_label` در `services.py`
  و یک تست ماتریسی در `ledger/test_dual_mode.py`.
