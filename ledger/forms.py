from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone

from .textnorm import name_key, normalize_text, parse_jalali_month
from .jalali import (
    add_jalali_months,
    format_jalali,
    parse_jalali_date,
    parse_time,
    to_jalali_date,
)
from .models import (
    AppSettings,
    AiProfile,
    CommissionSettlement,
    Customer,
    ImportRow,
    InstallmentFollowUp,
    Payment,
    PosDevice,
    Product,
    Sale,
    Seller,
)


class JalaliDateField(forms.Field):
    widget = forms.TextInput(attrs={"placeholder": "۱۴۰۳/۰۵/۱۲", "class": "jalali-date"})

    def to_python(self, value):
        if value in self.empty_values:
            return None
        parsed = parse_jalali_date(str(value))
        if parsed is None:
            raise ValidationError("تاریخ شمسی معتبر نیست؛ نمونه: ۱۴۰۳/۰۵/۱۲")
        return parsed

    def prepare_value(self, value):
        if hasattr(value, "year") and hasattr(value, "month"):
            try:
                return format_jalali(value)
            except Exception:
                return value
        return value


class MoneyField(forms.DecimalField):
    """فیلد مبلغ با نمایش زنده «به حروف» و جداکننده هزارگان در مرورگر."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("max_digits", 18)
        kwargs.setdefault("decimal_places", 2)
        kwargs.setdefault("min_value", Decimal("0"))
        super().__init__(*args, **kwargs)
        self.widget.attrs.update(
            {"class": "money-input", "inputmode": "numeric", "autocomplete": "off"}
        )

    def to_python(self, value):
        """ورودی «۲٬۵۰۰٬۰۰۰ تومان» یا «2,500,000» هم پذیرفته می‌شود."""
        if value in self.empty_values:
            return None
        text = normalize_text(value)
        for token in (",", "٬", "،", " ", "تومان", "تومن", "ریال"):
            text = text.replace(token, "")
        return super().to_python(text)


class SaleForm(forms.Form):
    customer = forms.ModelChoiceField(
        queryset=Customer.objects.filter(is_deleted=False),
        label="مشتری قبلی",
        required=False,
        widget=forms.HiddenInput,
    )
    customer_name = forms.CharField(
        max_length=160,
        required=False,
        label="نام مشتری (همین‌جا بنویسید)",
        widget=forms.TextInput(attrs={"list": "customer-options", "autocomplete": "off"}),
    )
    customer_phone = forms.CharField(
        max_length=40, required=False, label="تلفن مشتری",
        widget=forms.TextInput(attrs={"inputmode": "tel", "autocomplete": "off"}),
    )
    customer_national_code = forms.CharField(
        max_length=20, required=False, label="کد ملی مشتری",
        widget=forms.TextInput(attrs={"inputmode": "numeric", "autocomplete": "off"}),
    )
    customer_postal_code = forms.CharField(
        max_length=20, required=False, label="کد پستی مشتری",
        widget=forms.TextInput(attrs={"inputmode": "numeric", "autocomplete": "off"}),
    )
    customer_address = forms.CharField(
        max_length=300, required=False, label="آدرس مشتری",
        widget=forms.TextInput(attrs={"autocomplete": "off"}),
    )
    seller = forms.ModelChoiceField(
        queryset=Seller.objects.filter(active=True), label="فروشنده / ثبت‌کننده"
    )
    product = forms.ModelChoiceField(
        queryset=Product.objects.filter(is_deleted=False),
        required=False,
        label="کالا از لیست",
        empty_label="— کالای جدید / دستی —",
    )
    product_name = forms.CharField(max_length=180, required=False, label="نام کالا")
    model = forms.CharField(max_length=100, required=False, label="مدل")
    total_amount = MoneyField(required=False, label="مبلغ کل")
    invoice_discount = MoneyField(required=False, initial=0, label="تخفیف کلی فاکتور")
    items_json = forms.CharField(required=False, widget=forms.HiddenInput)
    sale_date = JalaliDateField(label="تاریخ فروش (شمسی)")
    sale_time = forms.CharField(max_length=8, required=False, label="ساعت")
    payment_type = forms.ChoiceField(choices=Sale.PaymentType.choices, label="نوع فروش")
    status = forms.ChoiceField(choices=Sale.Status.choices, label="وضعیت فروش")
    down_payment = MoneyField(initial=0, label="پیش‌پرداخت")
    installment_count = forms.IntegerField(
        min_value=0, max_value=120, required=False, initial=0, label="تعداد اقساط"
    )
    first_due_date = JalaliDateField(required=False, label="سررسید اولین قسط (شمسی)")
    notes = forms.CharField(widget=forms.Textarea(attrs={"rows": 3}), required=False, label="توضیحات")
    attachment = forms.ImageField(required=False, label="عکس فروش / برگه دفتر")
    clear_attachment = forms.BooleanField(required=False, label="حذف عکس فعلی")

    def __init__(self, *args, **kwargs):
        self.settings = AppSettings.load()
        super().__init__(*args, **kwargs)
        self.fields["total_amount"].label += f" ({self.settings.get_currency_display()})"
        self.fields["product_name"].widget.attrs.update(
            {"list": "product-options", "autocomplete": "off"}
        )
        product_id = self.initial.get("product")
        if product_id and not self.initial.get("product_name"):
            product = Product.objects.filter(pk=product_id, is_deleted=False).first()
            if product:
                self.initial.update({"product_name": product.name, "model": product.model})
        customer_id = self.initial.get("customer")
        if customer_id and not self.initial.get("customer_name"):
            customer = Customer.objects.filter(pk=customer_id).first()
            if customer:
                self.initial.update(
                    {
                        "customer_name": customer.name,
                        "customer_phone": customer.phone,
                        "customer_national_code": customer.national_code,
                        "customer_postal_code": customer.postal_code,
                        "customer_address": customer.address,
                    }
                )

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("installment_count") and not cleaned.get("first_due_date"):
            sale_date = cleaned.get("sale_date")
            cleaned["first_due_date"] = (
                add_jalali_months(sale_date, 1) if sale_date else None
            )
        if not cleaned.get("customer") and not (cleaned.get("customer_name") or "").strip():
            self.add_error("customer_name", "نام مشتری را وارد کنید یا یک مشتری قبلی را انتخاب کنید.")
        items = self._parse_items(cleaned.get("items_json") or "")
        if items is None:
            return cleaned
        cleaned["items"] = items
        if items:
            first = items[0]
            if not cleaned.get("product_name"):
                cleaned["product_name"] = first["product_name"]
            if not cleaned.get("model"):
                cleaned["model"] = first["model"]
            subtotal = sum((item["line_total"] for item in items), Decimal("0.00"))
            invoice_discount = cleaned.get("invoice_discount") or Decimal("0.00")
            if invoice_discount > subtotal:
                self.add_error("invoice_discount", "تخفیف فاکتور از جمع اقلام بیشتر است.")
            cleaned["total_amount"] = subtotal - invoice_discount
            if cleaned["total_amount"] <= 0:
                self.add_error(None, "مبلغ نهایی فاکتور باید بزرگ‌تر از صفر باشد.")
        elif not cleaned.get("product_name"):
            self.add_error("product_name", "نام کالا را وارد کنید یا حداقل یک ردیف به فاکتور اضافه کنید.")
            return cleaned
        elif not cleaned.get("total_amount"):
            self.add_error("total_amount", "مبلغ کل فروش را وارد کنید.")
            return cleaned
        if cleaned.get("payment_type") == Sale.PaymentType.INSTALLMENT:
            if (cleaned.get("installment_count") or 0) and cleaned.get(
                "down_payment", Decimal("0")
            ) >= cleaned.get("total_amount", Decimal("0")):
                raise ValidationError("در فروش اقساطی، پیش‌پرداخت نباید کل مبلغ را پوشش دهد.")
        return cleaned

    def _parse_items(self, raw: str):
        if not raw.strip():
            return []
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError):
            self.add_error("items_json", "ساختار ردیف‌های فاکتور معتبر نیست؛ صفحه را دوباره باز کنید.")
            return None
        if isinstance(parsed, dict):
            parsed = parsed.get("items", [])
        if not isinstance(parsed, list):
            self.add_error("items_json", "ساختار ردیف‌های فاکتور معتبر نیست.")
            return None
        items = []
        for index, raw_item in enumerate(parsed, start=1):
            if not isinstance(raw_item, dict):
                self.add_error("items_json", f"ردیف {index} معتبر نیست.")
                return None
            name = (raw_item.get("product_name") or "").strip()
            if not name:
                self.add_error("items_json", f"نام کالا در ردیف {index} لازم است.")
                return None
            try:
                quantity = Decimal(
                    normalize_text(str(raw_item.get("quantity") or "1")).replace(",", "")
                ).quantize(Decimal("0.01"))
                unit_price = Decimal(
                    normalize_text(str(raw_item.get("unit_price") or "0"))
                    .replace(",", "")
                    .replace("٬", "")
                ).quantize(Decimal("0.01"))
                discount = Decimal(
                    normalize_text(str(raw_item.get("discount_amount") or "0"))
                    .replace(",", "")
                    .replace("٬", "")
                ).quantize(Decimal("0.01"))
            except Exception:
                self.add_error("items_json", f"عدد ردیف {index} معتبر نیست.")
                return None
            gross = (quantity * unit_price).quantize(Decimal("0.01"))
            if quantity <= 0:
                self.add_error("items_json", f"تعداد ردیف {index} باید بزرگ‌تر از صفر باشد.")
                return None
            if unit_price < 0 or discount < 0 or discount > gross:
                self.add_error("items_json", f"قیمت یا تخفیف ردیف {index} معتبر نیست.")
                return None
            items.append(
                {
                    "position": index,
                    "product": raw_item.get("product") or None,
                    "product_id": raw_item.get("product_id") or None,
                    "product_name": name,
                    "model": (raw_item.get("model") or "").strip()[:100],
                    "quantity": quantity,
                    "unit_price": unit_price,
                    "discount_amount": discount,
                    "notes": (raw_item.get("notes") or "").strip()[:255],
                    "line_total": gross - discount,
                }
            )
        return items

    def _resolve_customer(self):
        """اگر نام در همان صفحه وارد شده باشد، مشتری را پیدا یا خودکار می‌سازد."""
        selected = self.cleaned_data.get("customer")
        name = normalize_text(self.cleaned_data.get("customer_name") or "")
        if not name:
            return selected
        phone = normalize_text(self.cleaned_data.get("customer_phone") or "")
        customer = None
        if phone:
            customer = Customer.objects.filter(is_deleted=False, phone=phone).first()
        if customer is None:
            customer = Customer.objects.filter(is_deleted=False, name_norm=name_key(name)).first()
        if customer is None:
            customer = Customer.objects.create(
                name=name,
                phone=phone,
                national_code=normalize_text(self.cleaned_data.get("customer_national_code") or ""),
                postal_code=normalize_text(self.cleaned_data.get("customer_postal_code") or ""),
                address=normalize_text(self.cleaned_data.get("customer_address") or ""),
            )
        else:
            changed = []
            for field, value in (
                ("phone", phone),
                ("national_code", normalize_text(self.cleaned_data.get("customer_national_code") or "")),
                ("postal_code", normalize_text(self.cleaned_data.get("customer_postal_code") or "")),
                ("address", normalize_text(self.cleaned_data.get("customer_address") or "")),
            ):
                if value and not getattr(customer, field):
                    setattr(customer, field, value)
                    changed.append(field)
            if changed:
                customer.save(update_fields=changed + ["updated_at"])
        return customer

    def service_data(self) -> dict:
        data = self.cleaned_data
        sale_date = data["sale_date"]
        sale_time = parse_time(data.get("sale_time"))
        return {
            "customer": self._resolve_customer(),
            "seller": data["seller"],
            "product": data.get("product"),
            "product_name": data.get("product_name", ""),
            "model": data.get("model", ""),
            "total_amount": data["total_amount"],
            "invoice_discount": data.get("invoice_discount") or Decimal("0.00"),
            "items": data.get("items") or [],
            "sale_datetime": timezone.make_aware(datetime.combine(sale_date, sale_time)),
            "payment_type": data["payment_type"],
            "status": data["status"],
            "down_payment": data.get("down_payment") or Decimal("0.00"),
            "installment_count": data.get("installment_count") or 0,
            "first_due_date": data.get("first_due_date"),
            "notes": data.get("notes", ""),
            "attachment": data.get("attachment"),
            "clear_attachment": data.get("clear_attachment", False),
        }

    @classmethod
    def from_sale(cls, sale: Sale):
        return cls(
            initial={
                "customer": sale.customer_id,
                "customer_name": sale.customer.name,
                "customer_phone": sale.customer.phone,
                "customer_national_code": sale.customer.national_code,
                "customer_postal_code": sale.customer.postal_code,
                "customer_address": sale.customer.address,
                "seller": sale.seller_id,
                "product": sale.product_id,
                "product_name": sale.product_name,
                "model": sale.model,
                "total_amount": sale.total_amount,
                "invoice_discount": sale.invoice_discount,
                "items_json": json.dumps(
                    [
                        {
                            "product_name": item.product_name,
                            "model": item.model,
                            "quantity": str(item.quantity),
                            "unit_price": str(item.unit_price),
                            "discount_amount": str(item.discount_amount),
                            "notes": item.notes,
                        }
                        for item in sale.items.all()
                    ]
                    or [
                        {
                            "product_name": sale.product_name,
                            "model": sale.model,
                            "quantity": "1",
                            "unit_price": str(sale.total_amount + sale.invoice_discount),
                            "discount_amount": "0",
                            "notes": "",
                        }
                    ],
                    ensure_ascii=False,
                ),
                "sale_date": format_jalali(sale.sale_datetime),
                "sale_time": sale.sale_datetime.astimezone(timezone.get_current_timezone()).strftime("%H:%M"),
                "payment_type": sale.payment_type,
                "status": sale.status,
                "down_payment": sale.down_payment,
                "installment_count": sale.installments.count(),
                "first_due_date": format_jalali(sale.installments.first().due_date)
                if sale.installments.exists()
                else "",
                "notes": sale.notes,
            }
        )


class PaymentForm(forms.Form):
    customer = forms.ModelChoiceField(
        queryset=Customer.objects.filter(is_deleted=False),
        label="مشتری",
        empty_label="انتخاب مشتری…",
    )
    sale = forms.ModelChoiceField(
        queryset=Sale.objects.select_related("customer").exclude(status=Sale.Status.RETURNED),
        required=False,
        label="فروش مرتبط",
        empty_label="— پرداخت مرتبط‌نشده —",
    )
    amount = MoneyField(min_value=Decimal("0.01"), label="مبلغ پرداخت")
    paid_date = JalaliDateField(label="تاریخ پرداخت (شمسی)")
    paid_time = forms.CharField(max_length=8, required=False, label="ساعت")
    method = forms.ChoiceField(choices=Payment.Method.choices, label="روش پرداخت")
    pos = forms.ModelChoiceField(
        queryset=PosDevice.objects.filter(active=True),
        required=False,
        label="پوز / حساب",
        empty_label="— بدون پوز —",
    )
    pos_name = forms.CharField(max_length=100, required=False, label="نام پوز/حساب (دستی)")
    reference = forms.CharField(max_length=100, required=False, label="شماره پیگیری / مرجع")
    note = forms.CharField(widget=forms.Textarea(attrs={"rows": 2}), required=False, label="توضیحات")
    receipt = forms.ImageField(required=False, label="عکس رسید (اختیاری)")
    confirm_duplicate = forms.BooleanField(required=False, label="این پرداخت تکراری نیست؛ تأیید می‌کنم")
    confirm_overpay = forms.BooleanField(required=False, label="مبلغ بیشتر از مانده را تأیید می‌کنم")

    def __init__(self, *args, **kwargs):
        self.settings = AppSettings.load()
        super().__init__(*args, **kwargs)
        self.fields["amount"].label += f" ({self.settings.get_currency_display()})"
        self.fields["receipt"].help_text = (
            "پیش از بارگذاری، شماره کامل کارت و رمز را بپوشانید؛ برنامه رمز و CVV2 را ذخیره نمی‌کند."
        )

    def clean(self):
        cleaned = super().clean()
        customer = cleaned.get("customer")
        sale = cleaned.get("sale")
        if customer and sale and sale.customer_id != customer.pk:
            raise ValidationError("فروش انتخاب‌شده به این مشتری تعلق ندارد.")
        return cleaned

    def service_data(self) -> dict:
        data = self.cleaned_data
        paid_date = data["paid_date"]
        paid_time = parse_time(data.get("paid_time"))
        return {
            "customer": data["customer"],
            "sale": data.get("sale"),
            "amount": data["amount"],
            "paid_at": timezone.make_aware(datetime.combine(paid_date, paid_time)),
            "method": data["method"],
            "pos": data.get("pos"),
            "pos_name": data.get("pos_name", ""),
            "reference": data.get("reference", ""),
            "note": data.get("note", ""),
            "receipt": data.get("receipt"),
        }


class CustomerForm(forms.ModelForm):
    class Meta:
        model = Customer
        fields = ["name", "phone", "national_code", "postal_code", "address", "note"]
        widgets = {
            "note": forms.Textarea(attrs={"rows": 3}),
            "name": forms.TextInput(
                attrs={"data-customer-name": "1", "autocomplete": "off"}
            ),
        }


class MergeCustomersForm(forms.Form):
    source = forms.ModelChoiceField(
        queryset=Customer.objects.filter(is_deleted=False),
        label="مشتری تکراری (حذف می‌شود)",
        empty_label="انتخاب مشتری…",
    )
    target = forms.ModelChoiceField(
        queryset=Customer.objects.filter(is_deleted=False),
        label="مشتری اصلی (باقی می‌ماند)",
        empty_label="انتخاب مشتری…",
    )
    confirm = forms.BooleanField(
        label="می‌دانم همه فروش‌ها و پرداخت‌های مشتری تکراری به مشتری اصلی منتقل می‌شود."
    )

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("source") and cleaned.get("source") == cleaned.get("target"):
            raise ValidationError("مشتری مبدأ و مقصد نباید یکی باشند.")
        return cleaned


class DayCloseForm(forms.Form):
    close_date = JalaliDateField(label="تاریخ روز (شمسی)")
    note = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 2}), required=False, label="توضیحات"
    )

    def __init__(self, pos_names, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.pos_names = list(pos_names)
        for index, name in enumerate(self.pos_names):
            self.fields[f"pos_{index}"] = MoneyField(
                required=False,
                initial=0,
                label=f"ته‌جمع {name}",
            )

    def reported(self) -> dict:
        result = {}
        for index, name in enumerate(self.pos_names):
            result[name] = self.cleaned_data.get(f"pos_{index}") or Decimal("0")
        return result


class PeriodUnlockForm(forms.Form):
    reason = forms.CharField(
        max_length=300,
        label="دلیل باز کردن قفل (برای تاریخچه)",
        widget=forms.Textarea(attrs={"rows": 2}),
    )


class ProductForm(forms.ModelForm):
    class Meta:
        model = Product
        fields = ["name", "brand", "model", "category", "default_price", "note"]
        widgets = {"note": forms.Textarea(attrs={"rows": 2})}


class SellerForm(forms.ModelForm):
    class Meta:
        model = Seller
        fields = ["name", "is_self", "active"]


class PosForm(forms.ModelForm):
    class Meta:
        model = PosDevice
        fields = ["name", "active"]


class SettingsForm(forms.ModelForm):
    followup_days = forms.IntegerField(
        required=False, min_value=0, max_value=30, label="پنجره یادآوری سررسیدهای نزدیک (روز)"
    )

    class Meta:
        model = AppSettings
        fields = [
            "store_name",
            "store_phone",
            "store_address",
            "currency",
            "commission_normal",
            "commission_self",
            "commission_mode",
            "commission_base",
            "commission_mode_confirmed",
            "followup_days",
        ]
        widgets = {"store_address": forms.TextInput()}
        labels = {
            "commission_normal": "درصد پایه روی هر فروش (٪)",
            "commission_self": "درصد اضافه وقتی خودم می‌فروشم (٪)",
            "commission_mode": "حالت محاسبه پورسانت",
            "commission_base": "مبنای پورسانت",
            "commission_mode_confirmed": "حالت پورسانت را بررسی و تأیید کردم",
            "followup_days": "تا چند روز آینده در صف یادآوری سررسید نمایش داده شود؟",
        }

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("commission_normal") is None or cleaned.get("commission_self") is None:
            raise ValidationError("درصدهای پورسانت را وارد کنید.")
        if cleaned.get("followup_days") is None:
            cleaned["followup_days"] = 2
        return cleaned


class AiProfileForm(forms.ModelForm):
    clear_api_key = forms.BooleanField(required=False, label="حذف کلید ذخیره‌شده")

    class Meta:
        model = AiProfile
        fields = [
            "name",
            "base_url",
            "api_key",
            "model",
            "vision_model",
            "transcription_model",
            "extra_prompt",
            "active",
        ]
        widgets = {
            "api_key": forms.PasswordInput(render_value=False, attrs={"autocomplete": "off"}),
            "extra_prompt": forms.Textarea(attrs={"rows": 4}),
        }
        help_texts = {
            "base_url": "نمونه: https://api.openai.com/v1 یا آدرس سرویس سازگار OpenAI",
            "vision_model": "برای خواندن عکس باید مدل Vision باشد؛ اگر خالی باشد از مدل اصلی استفاده می‌شود.",
            "transcription_model": "برای ضبط صدا در مرورگرهایی که Web Speech ندارند؛ مثلاً whisper-1 یا gpt-4o-transcribe.",
            "api_key": "پس از ذخیره فقط به‌صورت ماسک‌شده نمایش داده می‌شود.",
        }

    def __init__(self, *args, **kwargs):
        self.is_edit = bool(kwargs.get("instance") and kwargs["instance"].pk)
        super().__init__(*args, **kwargs)
        self._existing_key = self.instance.api_key if self.is_edit else ""
        self.fields["transcription_model"].required = False
        if self.is_edit:
            self.fields["api_key"].required = False
            self.fields["api_key"].help_text = (
                f"کلید فعلی: {self.instance.masked_key or 'ثبت نشده'} — برای تغییر، کلید جدید را وارد کنید."
            )

    def clean(self):
        cleaned = super().clean()
        if not self.is_edit and not cleaned.get("api_key"):
            raise ValidationError("وارد کردن کلید API برای پروفایل جدید لازم است.")
        return cleaned

    def save(self, commit=True):
        profile = super().save(commit=False)
        if self.is_edit and not self.cleaned_data.get("api_key"):
            # کلید ذخیره‌شده با ذخیرهٔ بدون تغییر فرم پاک نشود.
            profile.api_key = self._existing_key
        if self.cleaned_data.get("clear_api_key"):
            profile.api_key = ""
        if commit:
            profile.save()
        return profile


class ImportRowForm(forms.ModelForm):
    parsed_date = JalaliDateField(required=False, label="تاریخ شمسی")
    first_due_date = JalaliDateField(required=False, label="سررسید اولین قسط")
    amount = forms.DecimalField(
        max_digits=18, decimal_places=2, required=False, label="مبلغ"
    )

    class Meta:
        model = ImportRow
        fields = [
            "kind",
            "person_name",
            "customer_name",
            "product_name",
            "model",
            "amount",
            "amount_text",
            "currency",
            "percent",
            "parsed_date",
            "time_text",
            "pos_name",
            "payment_type",
            "installment_count",
            "first_due_date",
            "duplicate_confirmed",
        ]

    def clean(self):
        cleaned = super().clean()
        if (
            cleaned.get("kind") == ImportRow.Kind.SALE
            and not cleaned.get("product_name")
            and not self.instance.items
        ):
            raise ValidationError("نام کالا برای ردیف فروش لازم است.")
        return cleaned


class InstallmentFollowUpForm(forms.ModelForm):
    promise_date = JalaliDateField(required=False, label="تاریخ وعده پرداخت (شمسی)")

    class Meta:
        model = InstallmentFollowUp
        fields = ["result", "promise_date", "note"]
        widgets = {"note": forms.TextInput(attrs={"maxlength": 500, "placeholder": "مثلاً گفت پنجشنبه حقوق می‌گیرم کارت به کارت می‌کنم"})}

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("result") == InstallmentFollowUp.Result.PROMISED and not cleaned.get("promise_date"):
            self.add_error("promise_date", "برای وعده پرداخت، تاریخ وعده را وارد کنید.")
        return cleaned


class CommissionSettlementForm(forms.ModelForm):
    settled_date = JalaliDateField(label="تاریخ تسویه (شمسی)")
    amount = MoneyField(min_value=Decimal("0.01"), label="مبلغ دریافت‌شده")
    period_month = forms.CharField(
        max_length=10,
        required=False,
        label="ماه تسویه‌شده (مثلاً ۱۴۰۳/۰۵) — اختیاری",
        help_text="اگر پُر شود، آن ماه قفل می‌شود تا رکوردهایش بی‌صدا تغییر نکنند.",
    )

    class Meta:
        model = CommissionSettlement
        fields = ["amount", "note", "reference"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["amount"].label = "مبلغ دریافت‌شده"

    def clean_period_month(self):
        raw = (self.cleaned_data.get("period_month") or "").strip()
        if not raw:
            return ""
        parsed = parse_jalali_month(raw)
        if not parsed:
            raise ValidationError("ماه را به شکل ۱۴۰۳/۰۵ وارد کنید.")
        return parsed

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.settled_at = timezone.make_aware(
            datetime.combine(self.cleaned_data["settled_date"], datetime.min.time())
        )
        period = self.cleaned_data.get("period_month") or None
        if period:
            obj.period_year, obj.period_month = period
        if commit:
            obj.save()
        return obj


class QuickEntryForm(forms.Form):
    text = forms.CharField(
        widget=forms.Textarea(
            attrs={
                "rows": 4,
                "placeholder": "مثال: امروز خودم یه لباسشویی پاکشوما فروختم ۲۸ تومن به خانم احمدی، ۱۰ تومن کارت کشید پوز ملت ساعت ۵ عصر، بقیه ۲ تا قسط ماهانه",
            }
        ),
        label="متن خودمانی",
    )


class BackupRestoreForm(forms.Form):
    archive = forms.FileField(label="فایل فشرده پشتیبان (.zip)")
    confirm_restore = forms.BooleanField(
        label="می‌دانم بازیابی، داده‌های فعلی را بازنویسی می‌کند و تأیید می‌کنم."
    )


class ExportForm(forms.Form):
    from_date = JalaliDateField(required=False, label="از تاریخ")
    to_date = JalaliDateField(required=False, label="تا تاریخ")
    seller = forms.ModelChoiceField(
        queryset=Seller.objects.filter(active=True), required=False, label="فروشنده"
    )
    customer = forms.ModelChoiceField(
        queryset=Customer.objects.filter(is_deleted=False), required=False, label="مشتری"
    )
    pos = forms.ModelChoiceField(
        queryset=PosDevice.objects.filter(active=True), required=False, label="پوز"
    )
    sale_type = forms.ChoiceField(
        choices=[("", "همه"), ("self", "فروش خودم"), ("other", "فروش دیگران")],
        required=False,
        label="نوع فروش",
    )

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("from_date") and cleaned.get("to_date"):
            if cleaned["from_date"] > cleaned["to_date"]:
                raise ValidationError("تاریخ شروع بعد از تاریخ پایان است.")
        return cleaned


class MyInstallmentForm(forms.Form):
    """اقساطی که خودم باید بپردازم؛ با تعداد، چند قسط ماهانه پشت سر هم ساخته می‌شود."""

    title = forms.CharField(max_length=180, label="بابت (مثلاً قسط یخچال خانه)")
    creditor = forms.CharField(max_length=160, required=False, label="طلبکار / فروشگاه")
    amount = MoneyField(min_value=Decimal("0.01"), label="مبلغ هر قسط")
    due_date = JalaliDateField(label="سررسید اولین قسط (شمسی)")
    count = forms.IntegerField(
        min_value=1, max_value=60, initial=1, label="چند قسط پشت سر هم (ماهانه)"
    )
    note = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 2}), required=False, label="توضیحات"
    )

    def rows(self) -> list[dict]:
        data = self.cleaned_data
        count = int(data.get("count") or 1)
        return [
            {
                "title": data["title"].strip(),
                "creditor": (data.get("creditor") or "").strip(),
                "amount": data["amount"],
                "due_date": add_jalali_months(data["due_date"], index),
                "note": (data.get("note") or "").strip(),
            }
            for index in range(count)
        ]


class ChequeForm(forms.Form):
    customer = forms.ModelChoiceField(
        queryset=Customer.objects.filter(is_deleted=False),
        label="مشتری",
        empty_label="انتخاب مشتری…",
    )
    sale = forms.ModelChoiceField(
        queryset=Sale.objects.select_related("customer").exclude(status=Sale.Status.RETURNED),
        required=False,
        label="فروش مرتبط",
        empty_label="— بدون فروش مشخص —",
    )
    amount = MoneyField(min_value=Decimal("0.01"), label="مبلغ چک")
    number = forms.CharField(max_length=60, label="شماره چک")
    bank_name = forms.CharField(max_length=120, required=False, label="بانک")
    due_date = JalaliDateField(label="تاریخ چک (شمسی)")
    pos = forms.ModelChoiceField(
        queryset=PosDevice.objects.filter(active=True),
        required=False,
        label="حساب واریز",
        empty_label="— حساب پیش‌فرض —",
    )
    note = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 2}), required=False, label="توضیحات"
    )

    def __init__(self, *args, **kwargs):
        self.settings = AppSettings.load()
        super().__init__(*args, **kwargs)
        self.fields["amount"].label += f" ({self.settings.get_currency_display()})"

    def clean(self):
        cleaned = super().clean()
        customer = cleaned.get("customer")
        sale = cleaned.get("sale")
        if customer and sale and sale.customer_id != customer.pk:
            raise ValidationError("فروش انتخاب‌شده به این مشتری تعلق ندارد.")
        return cleaned

    def service_data(self) -> dict:
        data = self.cleaned_data
        return {
            "customer": data["customer"],
            "sale": data.get("sale"),
            "amount": data["amount"],
            "number": data["number"].strip(),
            "bank_name": (data.get("bank_name") or "").strip(),
            "due_date": data["due_date"],
            "pos": data.get("pos"),
            "note": (data.get("note") or "").strip(),
        }


class ReminderForm(forms.Form):
    custom_text = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 3}), required=False, label="متن دلخواه (اختیاری)"
    )
