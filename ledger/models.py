from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Sum
from django.utils import timezone

from .defaults import DEFAULT_STORE_NAME, DEFAULT_TRUST_ACCOUNT
from .jalali import MONTHS, commission_payout_date, to_jalali_date
from .textnorm import normalize_text, name_key


MONEY = {"max_digits": 18, "decimal_places": 2, "default": Decimal("0.00")}
RATE = {"max_digits": 6, "decimal_places": 2, "default": Decimal("0.00")}

# یادداشت ثابت پرداخت‌هایی که فرم فروش می‌سازد؛ برای تشخیص و مقایسه هنگام ویرایش.
CASH_PAYMENT_NOTE = "پرداخت نقدی فروش"
DOWN_PAYMENT_NOTE = "پیش‌پرداخت فروش"


def _money(value) -> Decimal:
    return Decimal(str(value or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class TimeStamped(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class AppSettings(models.Model):
    class Currency(models.TextChoices):
        TOMAN = "toman", "تومان"
        RIAL = "rial", "ریال"

    class CommissionMode(models.TextChoices):
        REPLACE = "replace", "جایگزین (نرخ فروش خودم = همین درصد)"
        SUM = "sum", "جمع (پایه + درصد اضافهٔ خودم) — فقط برای سازگاری با سوابق قدیمی"

    class OperatingMode(models.TextChoices):
        OWNER = "owner", "مالک فروشگاه (تمام درآمد فروش برای من)"
        SELLER = "seller", "فروشندهٔ پورسانتی (فقط پورسانت درآمد من است)"

    class CommissionBase(models.TextChoices):
        TOTAL = "total", "مبلغ کل فروش"
        COLLECTED = "collected", "مبالغ وصول‌شده"

    store_name = models.CharField(max_length=120, default=DEFAULT_STORE_NAME)
    store_phone = models.CharField(max_length=40, blank=True)
    store_address = models.CharField(max_length=300, blank=True)
    currency = models.CharField(max_length=10, choices=Currency.choices, default=Currency.TOMAN)
    operating_mode = models.CharField(
        max_length=10,
        choices=OperatingMode.choices,
        default=OperatingMode.SELLER,
        verbose_name="حالت کاری (Operating Mode)",
        help_text="در حالت فروشنده، مبلغ فروش درآمد شخصی شما نیست و فقط پورسانت طلب شماست.",
    )
    commission_normal = models.DecimalField(**RATE, validators=[MinValueValidator(0)])
    # نرخ پورسانت فروش من؛ فروش همکارها از commission_normal استفاده می‌کند.
    commission_self = models.DecimalField(**RATE, validators=[MinValueValidator(0)])
    commission_mode = models.CharField(
        max_length=12, choices=CommissionMode.choices, default=CommissionMode.REPLACE
    )
    commission_base = models.CharField(
        max_length=12, choices=CommissionBase.choices, default=CommissionBase.TOTAL
    )
    commission_mode_confirmed = models.BooleanField(
        default=False,
        help_text="کاربر حالت جایگزین/جمع را دیده و تأیید کرده است.",
    )
    followup_days = models.PositiveSmallIntegerField(
        default=2,
        validators=[MinValueValidator(0), MaxValueValidator(30)],
        verbose_name="پنجره یادآوری سررسیدهای نزدیک (روز)",
    )
    rubika_token = models.CharField(
        max_length=200, blank=True, verbose_name="توکن ربات روبیکا"
    )
    telegram_token = models.CharField(
        max_length=200, blank=True, verbose_name="توکن ربات تلگرام"
    )
    bale_token = models.CharField(
        max_length=200, blank=True, verbose_name="توکن ربات بله"
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "تنظیمات برنامه"
        verbose_name_plural = "تنظیمات برنامه"

    @staticmethod
    def mask_token(value: str) -> str:
        token = (value or "").strip()
        if not token:
            return ""
        if len(token) <= 4:
            return "••••"
        return f"••••••••{token[-4:]}"

    @property
    def masked_rubika_token(self) -> str:
        return self.mask_token(self.rubika_token)

    @property
    def masked_telegram_token(self) -> str:
        return self.mask_token(self.telegram_token)

    @property
    def masked_bale_token(self) -> str:
        return self.mask_token(self.bale_token)

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @property
    def is_seller_mode(self) -> bool:
        return self.operating_mode == self.OperatingMode.SELLER

    @property
    def operating_mode_label(self) -> str:
        return "فروشندهٔ پورسانتی" if self.is_seller_mode else "مالک فروشگاه"

    @classmethod
    def load(cls) -> "AppSettings":
        obj, _ = cls.objects.get_or_create(
            pk=1,
            defaults={
                # قاعده فروشگاه: ۱٪ برای فروش همکارها و ۳٪ برای فروش خودم،
                # مستقل از روز هفته.
                "commission_normal": Decimal("1.00"),
                "commission_self": Decimal("3.00"),
                "commission_mode": cls.CommissionMode.REPLACE,
                "operating_mode": cls.OperatingMode.SELLER,
            },
        )
        return obj


class Seller(TimeStamped):
    name = models.CharField(max_length=120)
    is_self = models.BooleanField(default=False, verbose_name="خودم هستم")
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["-is_self", "name"]
        verbose_name = "فروشنده"
        verbose_name_plural = "فروشنده‌ها"

    def __str__(self) -> str:
        return f"{self.name}{' (خودم)' if self.is_self else ''}"


class Customer(TimeStamped):
    name = models.CharField(max_length=160)
    name_norm = models.CharField(max_length=200, blank=True, db_index=True)
    phone = models.CharField(max_length=40, blank=True)
    national_code = models.CharField(max_length=20, blank=True)
    postal_code = models.CharField(max_length=20, blank=True)
    address = models.CharField(max_length=300, blank=True)
    note = models.TextField(blank=True)
    rubika_chat_id = models.CharField(
        max_length=120, blank=True, verbose_name="شناسه چت روبیکا"
    )
    telegram_chat_id = models.CharField(
        max_length=120, blank=True, verbose_name="شناسه چت تلگرام"
    )
    bale_chat_id = models.CharField(
        max_length=120, blank=True, verbose_name="شناسه چت بله"
    )
    is_deleted = models.BooleanField(default=False)

    class Meta:
        ordering = ["name"]
        verbose_name = "مشتری"
        verbose_name_plural = "مشتری‌ها"

    def __str__(self) -> str:
        return self.name

    def save(self, *args, **kwargs):
        self.name = normalize_text(self.name)
        self.name_norm = name_key(self.name)
        super().save(*args, **kwargs)


class Product(TimeStamped):
    name = models.CharField(max_length=180)
    name_norm = models.CharField(max_length=200, blank=True, db_index=True)
    brand = models.CharField(max_length=100, blank=True)
    model = models.CharField(max_length=100, blank=True)
    category = models.CharField(max_length=100, blank=True)
    default_price = models.DecimalField(**MONEY)
    note = models.TextField(blank=True)
    is_deleted = models.BooleanField(default=False)

    class Meta:
        ordering = ["name"]
        verbose_name = "کالا"
        verbose_name_plural = "کالاها"

    def __str__(self) -> str:
        return f"{self.name}{f' - {self.model}' if self.model else ''}"

    def save(self, *args, **kwargs):
        self.name = normalize_text(self.name)
        self.name_norm = name_key(self.name)
        super().save(*args, **kwargs)


class TrashEntry(models.Model):
    """سطل بازیافت: حذف نرم با امکان بازگردانی تا ۳۰ روز."""

    RETENTION_DAYS = 30

    class Entity(models.TextChoices):
        CUSTOMER = "customer", "مشتری"
        PRODUCT = "product", "کالا"

    entity = models.CharField(max_length=20, choices=Entity.choices)
    object_id = models.PositiveIntegerField()
    label = models.CharField(max_length=200)
    payload = models.JSONField(default=dict, blank=True)
    deleted_at = models.DateTimeField(default=timezone.now)
    restored_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-deleted_at"]
        verbose_name = "مورد حذف‌شده"
        verbose_name_plural = "سطل بازیافت"

    def __str__(self) -> str:
        return f"{self.get_entity_display()}: {self.label}"

    @property
    def days_left(self) -> int:
        elapsed = (timezone.now() - self.deleted_at).days
        return max(0, self.RETENTION_DAYS - elapsed)

    @property
    def is_expired(self) -> bool:
        return self.days_left <= 0


class PeriodLock(models.Model):
    """قفل یک ماه شمسی پس از تسویه پورسانت."""

    year = models.PositiveIntegerField()
    month = models.PositiveSmallIntegerField()
    active = models.BooleanField(default=True)
    locked_at = models.DateTimeField(default=timezone.now)
    unlocked_at = models.DateTimeField(null=True, blank=True)
    unlock_reason = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-year", "-month"]
        verbose_name = "قفل دوره"
        verbose_name_plural = "قفل دوره‌ها"
        constraints = [
            models.UniqueConstraint(fields=["year", "month"], name="unique_period_lock")
        ]

    def __str__(self) -> str:
        return self.label

    @property
    def label(self) -> str:
        if 1 <= self.month <= 12:
            return f"{MONTHS[self.month - 1]} {self.year}"
        return f"{self.year}/{self.month}"

    @classmethod
    def is_locked(cls, when) -> bool:
        if when is None:
            return False
        day = when.date() if hasattr(when, "date") and callable(when.date) else when
        jdate = to_jalali_date(day)
        if jdate is None:
            return False
        return cls.objects.filter(year=jdate.year, month=jdate.month, active=True).exists()


class DayClose(models.Model):
    """بستن روز: جمع برگه ته‌جمع پوزها در مقایسه با تراکنش‌های ثبت‌شده."""

    close_date = models.DateField(unique=True)
    lines = models.JSONField(default=list, blank=True)
    total_reported = models.DecimalField(**MONEY)
    total_actual = models.DecimalField(**MONEY)
    difference = models.DecimalField(**MONEY)
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-close_date"]
        verbose_name = "بستن روز"
        verbose_name_plural = "بستن روزها"

    def __str__(self) -> str:
        return f"بستن روز {self.close_date}"


class PosDevice(TimeStamped):
    name = models.CharField(max_length=100, unique=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "پوز / حساب"
        verbose_name_plural = "پوزها و حساب‌ها"

    def __str__(self) -> str:
        return self.name


class ImportPage(TimeStamped):
    class Status(models.TextChoices):
        PENDING = "pending", "در انتظار پردازش"
        PROCESSING = "processing", "در حال پردازش"
        DONE = "done", "پردازش‌شده"
        ERROR = "error", "خطا"
        REVIEWED = "reviewed", "بازبینی‌شده"

    image = models.ImageField(upload_to="ledger/pages/%Y/%m/")
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.PENDING)
    raw_response = models.TextField(blank=True)
    error = models.TextField(blank=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "صفحه دفتر"
        verbose_name_plural = "صفحات دفتر"

    def __str__(self) -> str:
        return self.image.name.rsplit("/", 1)[-1] if self.image else f"صفحه {self.pk}"

    @property
    def approved_count(self) -> int:
        return self.rows.filter(status="approved").count()


class Sale(TimeStamped):
    class PaymentType(models.TextChoices):
        CASH = "cash", "نقدی"
        INSTALLMENT = "installment", "اقساطی"

    class Status(models.TextChoices):
        ACTIVE = "active", "فعال"
        CORRECTED = "corrected", "اصلاح‌شده"
        RETURNED = "returned", "برگشت‌خورده"

    class InstallmentOwner(models.TextChoices):
        SELF = "self", "خودم"
        PARTNER = "partner", "بر عهده همکار"

    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="sales")
    seller = models.ForeignKey(Seller, on_delete=models.PROTECT, related_name="sales")
    seller_is_self = models.BooleanField(default=False)
    # حالت کاری و قانون پورسانت هنگام ثبت، برای اینکه تغییرات آینده سابقه را عوض نکند.
    operating_mode = models.CharField(
        max_length=10,
        choices=AppSettings.OperatingMode.choices,
        default=AppSettings.OperatingMode.SELLER,
        verbose_name="حالت کاری هنگام ثبت",
    )
    commission_reason = models.CharField(max_length=60, blank=True, verbose_name="قانون اعمال‌شده")
    invoice_number = models.CharField(max_length=40, blank=True, db_index=True, verbose_name="شماره فاکتور")
    product = models.ForeignKey(
        Product, on_delete=models.SET_NULL, null=True, blank=True, related_name="sales"
    )
    product_name = models.CharField(max_length=180)
    model = models.CharField(max_length=100, blank=True)
    total_amount = models.DecimalField(**MONEY)
    invoice_discount = models.DecimalField(**MONEY)
    store_profit_percent = models.DecimalField(**RATE)
    commission_rate = models.DecimalField(**RATE)
    commission_base_type = models.CharField(
        max_length=12, choices=AppSettings.CommissionBase.choices, default="total"
    )
    commission_base_amount = models.DecimalField(**MONEY)
    commission_amount = models.DecimalField(**MONEY)
    commission_reversed = models.DecimalField(**MONEY)
    sale_datetime = models.DateTimeField(default=timezone.now)
    payment_type = models.CharField(
        max_length=12, choices=PaymentType.choices, default=PaymentType.CASH
    )
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.ACTIVE)
    # اقساط (و پیش‌پرداخت) این فروش را چه کسی ثبت و پیگیری می‌کند.
    installments_owner = models.CharField(
        max_length=10,
        choices=InstallmentOwner.choices,
        default=InstallmentOwner.SELF,
        verbose_name="مسئول اقساط",
    )
    down_payment = models.DecimalField(**MONEY)
    notes = models.TextField(blank=True)
    attachment = models.ImageField(upload_to="ledger/sales/%Y/%m/", blank=True, null=True)
    source_import_page = models.ForeignKey(
        "ImportPage", on_delete=models.SET_NULL, null=True, blank=True, related_name="sales"
    )

    class Meta:
        ordering = ["-sale_datetime"]
        verbose_name = "فروش"
        verbose_name_plural = "فروش‌ها"
        indexes = [
            models.Index(fields=["sale_datetime"]),
            models.Index(fields=["status"]),
            models.Index(fields=["customer", "sale_datetime"]),
        ]

    def __str__(self) -> str:
        return f"فروش {self.items_summary} - {self.customer}"

    @property
    def items_summary(self) -> str:
        """خلاصه خوانا برای فهرست و جست‌وجو."""
        items = list(self.items.all())
        if not items:
            return self.product_name
        first = items[0].product_name
        extra = len(items) - 1
        if not extra:
            return first
        persian = str(extra).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
        return f"{first} + {persian} کالای دیگر"

    @property
    def items_subtotal(self) -> Decimal:
        """جمع ردیف‌ها؛ برای رکوردهای قدیمی بدون ردیف، مبلغ خود فروش مبنا است."""
        items = list(self.items.all())
        if not items:
            return _money(self.total_amount + self.invoice_discount)
        return _money(sum((item.line_total for item in items), Decimal("0.00")))

    @property
    def installments_on_partner(self) -> bool:
        return self.installments_owner == self.InstallmentOwner.PARTNER

    @property
    def store_profit_amount(self) -> Decimal:
        return (self.total_amount * self.store_profit_percent / Decimal("100")).quantize(
            Decimal("0.01")
        )

    @property
    def paid_amount(self) -> Decimal:
        value = self.payments.filter(is_void=False).aggregate(total=Sum("amount"))["total"]
        return value or Decimal("0.00")

    @property
    def remaining_amount(self) -> Decimal:
        return max(Decimal("0.00"), self.total_amount - self.paid_amount)

    @property
    def net_commission(self) -> Decimal:
        return self.commission_amount - self.commission_reversed

    @property
    def commission_due_date(self):
        """پورسانت این فروش، اول ماه بعد از ماه فروش قابل دریافت است."""
        return commission_payout_date(self.sale_datetime)

    @property
    def commission_paid_amount(self) -> Decimal:
        value = self.commission_payout_lines.aggregate(total=Sum("amount"))["total"]
        return _money(value or 0)

    @property
    def commission_remaining_amount(self) -> Decimal:
        return max(Decimal("0.00"), self.net_commission - self.commission_paid_amount)

    @property
    def commission_status(self) -> str:
        """وضعیت پورسانت: پرداخت‌شده، بخشی، سررسیدشده، در انتظار، اصلاح‌شده، لغوشده."""
        if self.status == Sale.Status.RETURNED:
            return "cancelled"
        if self.status == Sale.Status.CORRECTED:
            return "corrected"
        if self.commission_remaining_amount <= 0:
            return "paid"
        if self.commission_paid_amount > 0:
            return "partial"
        due = self.commission_due_date
        if due and due <= timezone.localdate():
            return "due"
        return "pending"

    @property
    def commission_status_label(self) -> str:
        return {
            "paid": "پرداخت‌شده",
            "partial": "پرداخت جزئی",
            "due": "سررسیدشده",
            "pending": "در انتظار تسویه",
            "corrected": "اصلاح‌شده",
            "cancelled": "لغوشده (برگشت فروش)",
        }.get(self.commission_status, "")


class SaleItem(TimeStamped):
    sale = models.ForeignKey(Sale, on_delete=models.CASCADE, related_name="items")
    position = models.PositiveSmallIntegerField(default=1)
    product = models.ForeignKey(
        Product, on_delete=models.SET_NULL, null=True, blank=True, related_name="sale_items"
    )
    product_name = models.CharField(max_length=180)
    model = models.CharField(max_length=100, blank=True)
    quantity = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("1"))
    unit_price = models.DecimalField(**MONEY)
    discount_amount = models.DecimalField(**MONEY)
    notes = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["position", "pk"]
        verbose_name = "ردیف فروش"
        verbose_name_plural = "ردیف‌های فروش"
        indexes = [models.Index(fields=["sale", "position"])]

    def __str__(self) -> str:
        return f"{self.product_name} × {self.quantity}"

    @property
    def gross_amount(self) -> Decimal:
        return _money(self.quantity * self.unit_price)

    @property
    def line_total(self) -> Decimal:
        return max(Decimal("0.00"), _money(self.gross_amount - self.discount_amount))


class Installment(TimeStamped):
    sale = models.ForeignKey(Sale, on_delete=models.CASCADE, related_name="installments")
    number = models.PositiveIntegerField()
    due_date = models.DateField()
    amount = models.DecimalField(**MONEY)

    class Meta:
        ordering = ["due_date", "number"]
        verbose_name = "قسط"
        verbose_name_plural = "اقساط"
        constraints = [
            models.UniqueConstraint(fields=["sale", "number"], name="unique_installment_number"),
        ]

    def __str__(self) -> str:
        return f"قسط {self.number} - {self.sale.customer}"

    @property
    def paid_amount(self) -> Decimal:
        value = self.allocations.aggregate(total=Sum("amount"))["total"]
        return value or Decimal("0.00")

    @property
    def remaining_amount(self) -> Decimal:
        return max(Decimal("0.00"), self.amount - self.paid_amount)

    @property
    def is_overdue(self) -> bool:
        return self.remaining_amount > 0 and self.due_date < timezone.localdate()


class InstallmentFollowUp(TimeStamped):
    class Result(models.TextChoices):
        PAID = "paid", "پرداخت کرد"
        PROMISED = "promised", "وعده پرداخت داد"
        NO_ANSWER = "no_answer", "پاسخ نداد / در دسترس نبود"
        DISPUTE = "dispute", "اعتراض / نیاز به بررسی"

    installment = models.ForeignKey(
        Installment, on_delete=models.CASCADE, related_name="followups"
    )
    followed_at = models.DateTimeField(default=timezone.now, verbose_name="تاریخ و ساعت پیگیری")
    result = models.CharField(max_length=12, choices=Result.choices)
    promise_date = models.DateField(null=True, blank=True, verbose_name="تاریخ وعده پرداخت")
    note = models.CharField(max_length=500, blank=True, verbose_name="یادداشت کوتاه")

    class Meta:
        ordering = ["-followed_at", "-id"]
        verbose_name = "پیگیری قسط"
        verbose_name_plural = "پیگیری‌های اقساط"
        indexes = [models.Index(fields=["installment", "followed_at"])]

    def __str__(self) -> str:
        return f"{self.installment} - {self.get_result_display()}"

    def clean(self):
        if self.result == self.Result.PROMISED and not self.promise_date:
            raise ValidationError({"promise_date": "برای نتیجه «وعده پرداخت داد»، تاریخ وعده لازم است."})


class MyInstallment(TimeStamped):
    """قسطی که خودم باید بپردازم (خرید اقساطی یا بدهی شخصی خودم)."""

    class Status(models.TextChoices):
        OPEN = "open", "در انتظار پرداخت"
        PAID = "paid", "پرداخت‌شده"

    title = models.CharField(max_length=180, verbose_name="بابت")
    creditor = models.CharField(max_length=160, blank=True, verbose_name="طلبکار / فروشنده")
    amount = models.DecimalField(**MONEY)
    paid_amount = models.DecimalField(**MONEY)
    due_date = models.DateField(verbose_name="سررسید")
    paid_date = models.DateField(null=True, blank=True, verbose_name="تاریخ پرداخت")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    note = models.TextField(blank=True)

    class Meta:
        ordering = ["due_date", "id"]
        verbose_name = "قسط من"
        verbose_name_plural = "اقساط من"

    def __str__(self) -> str:
        return f"{self.title} - {self.due_date}"

    @property
    def remaining_amount(self) -> Decimal:
        return max(Decimal("0.00"), self.amount - self.paid_amount)

    @property
    def is_overdue(self) -> bool:
        return self.remaining_amount > 0 and self.due_date < timezone.localdate()


class Cheque(TimeStamped):
    """چک دریافتی از مشتری؛ پس از واریز، به پرداخت واقعی تبدیل می‌شود."""

    class Status(models.TextChoices):
        RECEIVED = "received", "در دست (دریافت‌شده)"
        DEPOSITED = "deposited", "واریزشده به حساب"
        BOUNCED = "bounced", "برگشتی"

    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="cheques")
    sale = models.ForeignKey(
        Sale, on_delete=models.SET_NULL, null=True, blank=True, related_name="cheques"
    )
    amount = models.DecimalField(**MONEY)
    number = models.CharField(max_length=60, verbose_name="شماره چک")
    bank_name = models.CharField(max_length=120, blank=True, verbose_name="بانک")
    due_date = models.DateField(verbose_name="تاریخ چک")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.RECEIVED)
    deposited_date = models.DateField(null=True, blank=True, verbose_name="تاریخ واریز")
    pos = models.ForeignKey(
        PosDevice, on_delete=models.SET_NULL, null=True, blank=True, related_name="cheques"
    )
    pos_name = models.CharField(max_length=100, blank=True)
    payment = models.OneToOneField(
        "Payment", on_delete=models.SET_NULL, null=True, blank=True, related_name="cheque"
    )
    note = models.TextField(blank=True)

    class Meta:
        ordering = ["due_date", "id"]
        verbose_name = "چک دریافتی"
        verbose_name_plural = "چک‌های دریافتی"
        indexes = [models.Index(fields=["status", "due_date"])]

    def __str__(self) -> str:
        return f"چک {self.number} - {self.customer}"

    @property
    def is_due(self) -> bool:
        return self.status == self.Status.RECEIVED and self.due_date <= timezone.localdate()


class Payment(TimeStamped):
    class Method(models.TextChoices):
        POS = "pos", "کارت‌خوان (پوز)"
        CASH = "cash", "نقدی"
        CARD_TO_CARD = "card_to_card", "کارت به کارت"
        CHEQUE = "cheque", "چک"
        TRANSFER = "transfer", "انتقال بانکی"

    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="payments")
    sale = models.ForeignKey(
        Sale, on_delete=models.SET_NULL, null=True, blank=True, related_name="payments"
    )
    amount = models.DecimalField(**MONEY)
    paid_at = models.DateTimeField(default=timezone.now)
    method = models.CharField(max_length=15, choices=Method.choices, default=Method.CASH)
    pos = models.ForeignKey(
        PosDevice, on_delete=models.SET_NULL, null=True, blank=True, related_name="payments"
    )
    pos_name = models.CharField(max_length=100, blank=True)
    reference = models.CharField(max_length=100, blank=True)
    note = models.TextField(blank=True)
    receipt = models.ImageField(upload_to="ledger/receipts/%Y/%m/", blank=True, null=True)
    source_import_page = models.ForeignKey(
        ImportPage, on_delete=models.SET_NULL, null=True, blank=True, related_name="payments"
    )
    is_void = models.BooleanField(default=False)
    duplicate_confirmed = models.BooleanField(default=False)

    class Meta:
        ordering = ["-paid_at"]
        verbose_name = "پرداخت"
        verbose_name_plural = "پرداخت‌ها"
        indexes = [
            models.Index(fields=["paid_at"]),
            models.Index(fields=["customer", "paid_at"]),
            models.Index(fields=["is_void"]),
        ]

    def __str__(self) -> str:
        return f"پرداخت {self.amount} - {self.customer}"

    @property
    def is_unlinked(self) -> bool:
        return self.sale_id is None

    @property
    def allocated_amount(self) -> Decimal:
        value = self.allocations.aggregate(total=Sum("amount"))["total"]
        return value or Decimal("0.00")


class InstallmentAllocation(TimeStamped):
    payment = models.ForeignKey(
        Payment, on_delete=models.CASCADE, related_name="allocations"
    )
    installment = models.ForeignKey(
        Installment, on_delete=models.CASCADE, related_name="allocations"
    )
    amount = models.DecimalField(**MONEY)

    class Meta:
        verbose_name = "تخصیص پرداخت به قسط"
        verbose_name_plural = "تخصیص پرداخت‌ها"
        constraints = [
            models.UniqueConstraint(
                fields=["payment", "installment"], name="unique_payment_installment"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.payment_id} → {self.installment_id}: {self.amount}"


class CommissionSettlement(TimeStamped):
    """پورسانت‌های قدیمی/برج: مبلغی که به من تعلق گرفته و ممکن است هنوز پرداخت نشده باشد."""

    title = models.CharField(max_length=120, blank=True, verbose_name="عنوان")
    amount = models.DecimalField(**MONEY)
    amount_paid = models.DecimalField(**MONEY, verbose_name="دریافت‌شده")
    counts_in_balance = models.BooleanField(
        default=True,
        verbose_name="در ماندهٔ طلب حساب شود",
        help_text="اگر خاموش شود، این پورسانت در جمع بدهی نمی‌آید ولی سابقه‌اش می‌ماند.",
    )
    counts_from = models.DateField(
        null=True,
        blank=True,
        verbose_name="از تاریخ سررسید حساب شود",
        help_text="خالی یعنی از تاریخ تسویه. تا این تاریخ، پورسانت در جمع بدهی نمی‌آید.",
    )
    settled_at = models.DateTimeField(default=timezone.now)
    note = models.TextField(blank=True)
    reference = models.CharField(max_length=100, blank=True)
    period_year = models.PositiveIntegerField(null=True, blank=True)
    period_month = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["-settled_at"]
        verbose_name = "تسویه پورسانت"
        verbose_name_plural = "تسویه‌های پورسانت"

    def __str__(self) -> str:
        return self.title or f"پورسانت برج {self.amount:,.0f}"

    @property
    def remaining_amount(self) -> Decimal:
        return _money(max(Decimal("0.00"), self.amount - self.amount_paid))

    @property
    def is_settled(self) -> bool:
        return self.remaining_amount <= 0

    @property
    def balance_date(self):
        """تاریخی که این پورسانت به ماندهٔ طلب اضافه می‌شود."""
        return self.counts_from or (self.settled_at.date() if self.settled_at else None)

    @property
    def status_label(self) -> str:
        if self.is_settled:
            return "پرداخت‌شده"
        if self.amount_paid > 0:
            return "پرداخت جزئی"
        return "سررسیدشده"


class CommissionPayout(TimeStamped):
    """سند دریافت پورسانت از فروشگاه؛ فقط با تخصیص به فروش‌ها مطالبات را کم می‌کند."""

    amount = models.DecimalField(**MONEY)
    paid_at = models.DateField(default=timezone.localdate, verbose_name="تاریخ دریافت")
    reference = models.CharField(max_length=100, blank=True, verbose_name="شماره پیگیری / مرجع")
    note = models.TextField(blank=True)

    class Meta:
        ordering = ["-paid_at", "-pk"]
        verbose_name = "دریافت پورسانت"
        verbose_name_plural = "دریافت‌های پورسانت"

    def __str__(self) -> str:
        return f"دریافت پورسانت {self.amount:,.0f} — {self.paid_at}"

    @property
    def allocated_amount(self) -> Decimal:
        value = self.lines.aggregate(total=Sum("amount"))["total"]
        return _money(value or 0)

    @property
    def unallocated_amount(self) -> Decimal:
        return _money(self.amount - self.allocated_amount)


class CommissionPayoutLine(TimeStamped):
    """تخصیص یک دریافت پورسانت به یک فروش مشخص؛ مانده و وضعیت هر فروش از همین‌جا می‌آید."""

    payout = models.ForeignKey(
        CommissionPayout, on_delete=models.CASCADE, related_name="lines"
    )
    sale = models.ForeignKey(Sale, on_delete=models.PROTECT, related_name="commission_payout_lines")
    amount = models.DecimalField(**MONEY)

    class Meta:
        ordering = ["payout__paid_at", "pk"]
        verbose_name = "ردیف دریافت پورسانت"
        verbose_name_plural = "ردیف‌های دریافت پورسانت"
        constraints = [
            models.UniqueConstraint(
                fields=["payout", "sale"], name="unique_payout_sale"
            )
        ]

    def __str__(self) -> str:
        return f"{self.payout_id} → فروش {self.sale_id}: {self.amount:,.0f}"


class MoneyAccount(TimeStamped):
    """حساب امانی مشترک: پولی که وارد این حساب می‌شود و بعد به چند جا منتقل می‌شود."""

    DEFAULT_NAME = DEFAULT_TRUST_ACCOUNT

    name = models.CharField(max_length=120, unique=True)
    note = models.TextField(blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "حساب امانی"
        verbose_name_plural = "حساب‌های امانی"

    def __str__(self) -> str:
        return self.name

    @classmethod
    def load(cls) -> "MoneyAccount":
        obj = cls.objects.filter(active=True).order_by("pk").first()
        if obj:
            return obj
        obj, _ = cls.objects.get_or_create(
            name=cls.DEFAULT_NAME,
            defaults={"note": "حساب واسط واریز مشتری‌ها و انتقال‌ها"},
        )
        return obj


class MoneyMovement(TimeStamped):
    """یک حرکت پول در حساب امانی: واریز مشتری یا انتقال از حساب."""

    class Direction(models.TextChoices):
        IN = "in", "واریز مشتری به حساب"
        OUT = "out", "انتقال از حساب"
        DEBT = "debt", "طلب من از او (او به من بدهکار است)"
        PAID = "paid", "دریافت از طلب او"

    class Method(models.TextChoices):
        POS = "pos", "کارت‌خوان (پوز)"
        CASH = "cash", "نقدی"
        CARD_TO_CARD = "card_to_card", "کارت به کارت"
        TRANSFER = "transfer", "انتقال بانکی"
        CHEQUE = "cheque", "چک"

    class Category(models.TextChoices):
        OTHER = "other", "سایر"
        CASH_DEBT = "cash_debt", "بدهی نقدی"
        PRIOR_DEBT = "prior_debt", "بدهی قبلی"
        TOWER_COMMISSION = "tower_commission", "پورسانت برج"
        CARD_PAYMENT = "card_payment", "پرداخت کارت به‌جای من"

    account = models.ForeignKey(
        MoneyAccount, on_delete=models.PROTECT, related_name="movements"
    )
    direction = models.CharField(max_length=4, choices=Direction.choices)
    person = models.ForeignKey(
        Customer,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="money_movements",
        verbose_name="شخص (مشتری)",
    )
    person_name = models.CharField(
        max_length=160, blank=True, verbose_name="نام شخص (اگر مشتری نیست)"
    )
    amount = models.DecimalField(
        **MONEY, validators=[MinValueValidator(Decimal("0.01"))]
    )
    method = models.CharField(max_length=15, choices=Method.choices, default=Method.POS)
    movement_date = models.DateField(default=timezone.localdate, verbose_name="تاریخ")
    reference = models.CharField(max_length=100, blank=True)
    note = models.TextField(blank=True)
    category = models.CharField(
        max_length=20, choices=Category.choices, default=Category.OTHER, verbose_name="دسته"
    )
    needs_review = models.BooleanField(
        default=False,
        verbose_name="نیازمند تأیید",
        help_text="ماهیت این تراکنش روشن نیست و نباید در ماندهٔ قطعی حساب شود.",
    )

    class Meta:
        ordering = ["-movement_date", "-pk"]
        verbose_name = "حرکت حساب امانی"
        verbose_name_plural = "حرکت‌های حساب امانی"
        indexes = [
            models.Index(fields=["account", "movement_date"]),
            models.Index(fields=["direction"]),
        ]

    def __str__(self) -> str:
        return f"{self.get_direction_display()} {self.amount:,.0f} — {self.person_label}"

    @property
    def person_label(self) -> str:
        if self.person_id:
            return self.person.name
        return (self.person_name or "").strip() or "بدون نام"

    @property
    def person_key(self) -> str:
        if self.person_id:
            return f"customer:{self.person_id}"
        return f"name:{name_key(self.person_name)}"

    @property
    def signed_amount(self) -> Decimal:
        """تأثیر روی ماندهٔ نقدی حساب؛ طلب و دریافت از طلب پول حساب را جابه‌جا نمی‌کنند."""
        if self.direction == self.Direction.IN:
            return self.amount
        if self.direction == self.Direction.OUT:
            return -self.amount
        return Decimal("0.00")


class AiProfile(TimeStamped):
    name = models.CharField(max_length=120, default="پروفایل پیش‌فرض")
    base_url = models.CharField(max_length=300, default="https://api.openai.com/v1")
    api_key = models.CharField(max_length=500, blank=True)
    model = models.CharField(max_length=160, default="gpt-4o-mini")
    vision_model = models.CharField(max_length=160, blank=True)
    transcription_model = models.CharField(
        max_length=160, default="whisper-1", blank=True, verbose_name="مدل تبدیل گفتار به متن"
    )
    extra_prompt = models.TextField(blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["-active", "-updated_at"]
        verbose_name = "پروفایل هوش مصنوعی"
        verbose_name_plural = "پروفایل‌های هوش مصنوعی"

    def __str__(self) -> str:
        return self.name

    @property
    def masked_key(self) -> str:
        key = (self.api_key or "").strip()
        if not key:
            return ""
        if len(key) <= 4:
            return "••••"
        return f"••••••••{key[-4:]}"

    @property
    def vision_model_name(self) -> str:
        return (self.vision_model or "").strip() or self.model

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.active:
            AiProfile.objects.exclude(pk=self.pk).filter(active=True).update(active=False)


class ImportRow(TimeStamped):
    class Kind(models.TextChoices):
        SALE = "sale", "فروش"
        PAYMENT = "payment", "پرداخت / قسط"

    class Status(models.TextChoices):
        PENDING = "pending", "در انتظار تأیید"
        APPROVED = "approved", "تأییدشده"
        REJECTED = "rejected", "ردشده"
        COMMITTED = "committed", "ثبت‌شده"

    page = models.ForeignKey(ImportPage, on_delete=models.CASCADE, related_name="rows")
    kind = models.CharField(max_length=10, choices=Kind.choices, blank=True)
    person_name = models.CharField(max_length=160, blank=True)
    customer_name = models.CharField(max_length=160, blank=True)
    customer = models.ForeignKey(
        Customer, on_delete=models.SET_NULL, null=True, blank=True, related_name="import_rows"
    )
    product_name = models.CharField(max_length=180, blank=True)
    model = models.CharField(max_length=100, blank=True)
    items = models.JSONField(default=list, blank=True)
    amount = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    amount_text = models.CharField(max_length=100, blank=True)
    currency = models.CharField(
        max_length=10, choices=AppSettings.Currency.choices, blank=True
    )
    percent = models.DecimalField(**RATE, null=True, blank=True)
    date_text = models.CharField(max_length=30, blank=True)
    parsed_date = models.DateField(null=True, blank=True)
    time_text = models.CharField(max_length=10, blank=True)
    pos_name = models.CharField(max_length=100, blank=True)
    payment_type = models.CharField(
        max_length=12, choices=Sale.PaymentType.choices, default=Sale.PaymentType.CASH
    )
    installment_count = models.PositiveIntegerField(default=0)
    first_due_date = models.DateField(null=True, blank=True)
    duplicate_confirmed = models.BooleanField(default=False)
    confidence = models.DecimalField(
        max_digits=4, decimal_places=3, null=True, blank=True
    )
    issues = models.JSONField(default=list, blank=True)
    raw = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    duplicate_reason = models.CharField(max_length=300, blank=True)
    committed_sale = models.OneToOneField(
        Sale, on_delete=models.SET_NULL, null=True, blank=True, related_name="import_row"
    )
    committed_payment = models.OneToOneField(
        Payment, on_delete=models.SET_NULL, null=True, blank=True, related_name="import_row"
    )

    class Meta:
        ordering = ["id"]
        verbose_name = "ردیف ورود از عکس"
        verbose_name_plural = "ردیف‌های ورود از عکس"


class AuditLog(models.Model):
    class Source(models.TextChoices):
        MANUAL = "manual", "دستی"
        AI_IMPORT = "ai_import", "ورود از عکس با تأیید کاربر"
        SYSTEM = "system", "سیستم"

    entity = models.CharField(max_length=50)
    object_id = models.CharField(max_length=50, blank=True)
    action = models.CharField(max_length=50)
    before = models.JSONField(default=dict, blank=True)
    after = models.JSONField(default=dict, blank=True)
    source = models.CharField(max_length=15, choices=Source.choices, default=Source.MANUAL)
    actor = models.CharField(max_length=100, default="کاربر محلی")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "تاریخچه تغییرات"
        verbose_name_plural = "تاریخچه تغییرات"
