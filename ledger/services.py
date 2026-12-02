from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import F, Q, Sum
from django.utils import timezone

from .jalali import (
    MONTHS,
    add_jalali_months,
    commission_payout_date,
    first_day_of_jalali_month,
    format_jalali,
    normalize_digits,
    parse_jalali_date,
    parse_time,
    to_jalali_date,
)
from .models import (
    AppSettings,
    AuditLog,
    Cheque,
    CommissionSettlement,
    Customer,
    DayClose,
    MyInstallment,
    PeriodLock,
    TrashEntry,
    ImportPage,
    ImportRow,
    Installment,
    InstallmentAllocation,
    Payment,
    Product,
    Sale,
    SaleItem,
    Seller,
)

CENT = Decimal("0.01")
HUNDRED = Decimal("100")


class LedgerError(Exception):
    """خطای قابل نمایش به کاربر."""


class DuplicatePaymentError(LedgerError):
    pass


def money(value) -> Decimal:
    try:
        return Decimal(str(value or 0)).quantize(CENT, rounding=ROUND_HALF_UP)
    except Exception:
        return Decimal("0.00")


def ensure_period_open(when, *, action: str = "ثبت یا ویرایش") -> None:
    """اگر ماه شمسی رکورد قفل شده باشد، جلوگیری از تغییر بی‌صدای عدد تسویه‌شده."""
    if when is None:
        return
    day = when.date() if hasattr(when, "date") and callable(when.date) else when
    if not PeriodLock.is_locked(day):
        return
    jdate = to_jalali_date(day)
    label = f"{MONTHS[jdate.month - 1]} {jdate.year}" if jdate else "این دوره"
    raise LedgerError(
        f"دوره {label} قفل است و {action} در آن مجاز نیست. "
        "اگر لازم است، از صفحه «پورسانت من» قفل را با ثبت دلیل باز کنید."
    )


def commission_rate(settings: AppSettings, is_self: bool) -> Decimal:
    normal = money(settings.commission_normal)
    own = money(settings.commission_self)
    if not is_self:
        return normal
    if settings.commission_mode == AppSettings.CommissionMode.SUM:
        return normal + own
    return own


def sale_collected(sale: Sale) -> Decimal:
    value = sale.payments.filter(is_void=False).aggregate(total=Sum("amount"))["total"]
    return money(value or 0)


def recalculate_commission(sale: Sale) -> Sale:
    """محاسبه فقط با Decimal؛ نرخ و مبنا روی فروش snapshot می‌ماند."""
    base_type = sale.commission_base_type
    if base_type == AppSettings.CommissionBase.COLLECTED:
        base = sale_collected(sale)
    else:
        base = money(sale.total_amount)
    amount = money(base * money(sale.commission_rate) / HUNDRED)
    sale.commission_base_amount = base
    sale.commission_amount = amount
    if sale.status == Sale.Status.RETURNED:
        sale.commission_reversed = amount
    else:
        sale.commission_reversed = Decimal("0.00")
    sale.save(
        update_fields=[
            "commission_base_amount",
            "commission_amount",
            "commission_reversed",
            "updated_at",
        ]
    )
    return sale


def _json_sale(sale: Sale) -> dict:
    return {
        "id": sale.pk,
        "customer": sale.customer.name,
        "seller": sale.seller.name,
        "seller_is_self": sale.seller_is_self,
        "product": sale.product_name,
        "model": sale.model,
        "invoice_discount": str(sale.invoice_discount),
        "items_subtotal": str(sale.items_subtotal),
        "items": [
            {
                "name": item.product_name,
                "model": item.model,
                "quantity": str(item.quantity),
                "unit_price": str(item.unit_price),
                "discount": str(item.discount_amount),
                "line_total": str(item.line_total),
            }
            for item in sale.items.all()
        ],
        "total": str(sale.total_amount),
        "store_profit_percent": str(sale.store_profit_percent),
        "commission_rate": str(sale.commission_rate),
        "commission_base_type": sale.commission_base_type,
        "commission_base_amount": str(sale.commission_base_amount),
        "commission_amount": str(sale.commission_amount),
        "commission_reversed": str(sale.commission_reversed),
        "sale_datetime": sale.sale_datetime.isoformat(),
        "payment_type": sale.payment_type,
        "status": sale.status,
        "down_payment": str(sale.down_payment),
    }


def _json_payment(payment: Payment) -> dict:
    return {
        "id": payment.pk,
        "customer": payment.customer.name,
        "sale_id": payment.sale_id,
        "amount": str(payment.amount),
        "paid_at": payment.paid_at.isoformat(),
        "method": payment.method,
        "pos": payment.pos_name,
        "reference": payment.reference,
        "note": payment.note,
        "is_void": payment.is_void,
    }


def audit(
    entity: str,
    object_id,
    action: str,
    before: dict | None = None,
    after: dict | None = None,
    source: str = AuditLog.Source.MANUAL,
    actor: str = "کاربر محلی",
) -> AuditLog:
    return AuditLog.objects.create(
        entity=entity,
        object_id=str(object_id or ""),
        action=action,
        before=before or {},
        after=after or {},
        source=source,
        actor=actor,
    )


def _installment_amounts(total: Decimal, count: int) -> list[Decimal]:
    count = int(count)
    if count <= 0:
        return []
    total = money(total)
    base = money(total / count)
    amounts = [base for _ in range(count)]
    amounts[-1] = money(total - base * (count - 1))
    return amounts


def build_installments(
    sale: Sale, count: int, first_due: date, remaining: Decimal | None = None
) -> list[Installment]:
    count = int(count or 0)
    if count <= 0:
        return []
    remaining = money(remaining if remaining is not None else sale.total_amount - sale.down_payment)
    if remaining <= 0:
        raise LedgerError("مانده‌ای برای قسط‌بندی وجود ندارد.")
    amounts = _installment_amounts(remaining, count)
    created: list[Installment] = []
    for index, amount in enumerate(amounts):
        created.append(
            Installment.objects.create(
                sale=sale,
                number=index + 1,
                due_date=add_jalali_months(first_due, index),
                amount=amount,
            )
        )
    return created


def _decimal_value(value, *, default=Decimal("0")) -> Decimal:
    text = normalize_digits(str(value if value is not None else ""))
    text = text.replace(",", "").replace("٬", "").replace("٫", ".").strip()
    if not text:
        return money(default)
    try:
        return money(Decimal(text))
    except Exception as exc:
        raise LedgerError("عدد واردشده در یکی از ردیف‌ها معتبر نیست.") from exc


def _build_sale_items(data: dict) -> tuple[list[dict], Decimal, Decimal, Decimal]:
    """اعتبارسنجی ردیف‌ها و برگرداندن جمع اقلام، تخفیف فاکتور و مبلغ نهایی."""
    invoice_discount = money(data.get("invoice_discount") or 0)
    if invoice_discount < 0:
        raise LedgerError("تخفیف فاکتور نمی‌تواند منفی باشد.")
    raw_items = data.get("items") or []
    if not raw_items:
        total = money(data.get("total_amount") or 0)
        if total <= 0:
            raise LedgerError("مبلغ کل فروش باید بزرگ‌تر از صفر باشد.")
        gross = money(total + invoice_discount)
        name = (data.get("product_name") or "کالای فروش").strip()
        return (
            [
                {
                    "position": 1,
                    "product": data.get("product"),
                    "product_name": name,
                    "model": (data.get("model") or "").strip(),
                    "quantity": Decimal("1"),
                    "unit_price": gross,
                    "discount_amount": Decimal("0.00"),
                    "notes": "",
                }
            ],
            gross,
            invoice_discount,
            total,
        )

    items = []
    subtotal = Decimal("0.00")
    for index, raw in enumerate(raw_items, start=1):
        if not isinstance(raw, dict):
            raise LedgerError(f"ردیف {index} معتبر نیست.")
        name = (raw.get("product_name") or "").strip()
        quantity = _decimal_value(raw.get("quantity"), default=Decimal("1"))
        unit_price = _decimal_value(raw.get("unit_price"), default=Decimal("0"))
        discount = _decimal_value(raw.get("discount_amount"), default=Decimal("0"))
        if not name:
            raise LedgerError(f"نام کالا در ردیف {index} لازم است.")
        if quantity <= 0:
            raise LedgerError(f"تعداد ردیف {index} باید بزرگ‌تر از صفر باشد.")
        if unit_price < 0:
            raise LedgerError(f"قیمت واحد ردیف {index} نمی‌تواند منفی باشد.")
        gross = money(quantity * unit_price)
        if discount < 0 or discount > gross + CENT:
            raise LedgerError(f"تخفیف ردیف {index} با مبلغ ردیف سازگار نیست.")
        product = raw.get("product")
        if product is None and raw.get("product_id"):
            product = Product.objects.filter(pk=raw.get("product_id")).first()
        if product is None:
            product = Product.objects.filter(name__iexact=name, is_deleted=False).first()
        line_total = money(gross - discount)
        subtotal += line_total
        items.append(
            {
                "position": index,
                "product": product,
                "product_name": name,
                "model": (raw.get("model") or "").strip()[:100],
                "quantity": quantity,
                "unit_price": unit_price,
                "discount_amount": discount,
                "notes": (raw.get("notes") or "").strip()[:255],
            }
        )
    subtotal = money(subtotal)
    if invoice_discount > subtotal + CENT:
        raise LedgerError("تخفیف فاکتور نمی‌تواند از جمع اقلام بیشتر باشد.")
    total = money(subtotal - invoice_discount)
    if total <= 0:
        raise LedgerError("مبلغ نهایی فاکتور باید بزرگ‌تر از صفر باشد.")
    return items, subtotal, invoice_discount, total


def create_sale(data: dict, *, actor: str = "کاربر محلی", source: str = AuditLog.Source.MANUAL) -> Sale:
    ensure_period_open(data.get("sale_datetime"))
    settings = AppSettings.load()
    customer = data["customer"]
    seller = data["seller"]
    items, _subtotal, invoice_discount, total = _build_sale_items(data)
    down_payment = money(data.get("down_payment") or 0)
    if total <= 0:
        raise LedgerError("مبلغ کل فروش باید بزرگ‌تر از صفر باشد.")
    if down_payment < 0 or down_payment > total:
        raise LedgerError("پیش‌پرداخت نمی‌تواند منفی یا بیشتر از مبلغ کل باشد.")
    if data.get("payment_type") == Sale.PaymentType.INSTALLMENT and data.get("installment_count"):
        if down_payment >= total:
            raise LedgerError("برای فروش اقساطی، پیش‌پرداخت نمی‌تواند کل مبلغ را پوشش دهد.")

    with transaction.atomic():
        sale = Sale.objects.create(
            customer=customer,
            seller=seller,
            seller_is_self=seller.is_self,
            product=data.get("product") or items[0]["product"],
            product_name=items[0]["product_name"],
            model=items[0]["model"],
            total_amount=total,
            invoice_discount=invoice_discount,
            store_profit_percent=money(data.get("store_profit_percent") or 0),
            commission_rate=commission_rate(settings, seller.is_self),
            commission_base_type=settings.commission_base,
            commission_base_amount=total,
            commission_amount=Decimal("0.00"),
            commission_reversed=Decimal("0.00"),
            sale_datetime=data["sale_datetime"],
            payment_type=data.get("payment_type") or Sale.PaymentType.CASH,
            status=data.get("status") or Sale.Status.ACTIVE,
            down_payment=down_payment,
            notes=(data.get("notes") or "").strip(),
            attachment=data.get("attachment"),
            source_import_page=data.get("source_import_page"),
        )
        for item in items:
            SaleItem.objects.create(sale=sale, **item)
        recalculate_commission(sale)

        if down_payment > 0:
            down_pos = data.get("down_payment_pos")
            prepayment = Payment.objects.create(
                customer=customer,
                sale=sale,
                amount=down_payment,
                paid_at=data["sale_datetime"],
                method=data.get("down_payment_method") or Payment.Method.CASH,
                pos=down_pos,
                pos_name=(data.get("down_payment_pos_name") or (down_pos.name if down_pos else "")).strip(),
                note="پیش‌پرداخت فروش",
                source_import_page=data.get("source_import_page"),
            )
            allocate_payment(prepayment)

        if sale.payment_type == Sale.PaymentType.INSTALLMENT and data.get("installment_count"):
            first_due = data.get("first_due_date") or add_jalali_months(
                sale.sale_datetime.date(), 1
            )
            build_installments(sale, int(data["installment_count"]), first_due)
        recalculate_commission(sale)
        audit("sale", sale.pk, "create", None, _json_sale(sale), source, actor)
    return sale


def update_sale(sale: Sale, data: dict, *, actor: str = "کاربر محلی") -> Sale:
    ensure_period_open(sale.sale_datetime)
    ensure_period_open(data.get("sale_datetime"))
    with transaction.atomic():
        old = _json_sale(sale)
        items, _subtotal, invoice_discount, total = _build_sale_items(data)
        if total <= 0:
            raise LedgerError("مبلغ کل فروش باید بزرگ‌تر از صفر باشد.")
        down_payment = money(data.get("down_payment") or 0)
        if down_payment < 0 or down_payment > total:
            raise LedgerError("پیش‌پرداخت معتبر نیست.")
        has_payments = sale.payments.filter(is_void=False).exists()
        if has_payments and data.get("installment_count") is not None:
            if sale.installments.exists():
                raise LedgerError(
                    "برای فروش دارای پرداخت، تغییر جدول اقساط مجاز نیست؛ ابتدا پرداخت‌ها را برگشت دهید."
                )

        sale.customer = data["customer"]
        sale.seller = data["seller"]
        sale.seller_is_self = data["seller"].is_self
        sale.product = data.get("product") or items[0]["product"]
        sale.product_name = items[0]["product_name"]
        sale.model = items[0]["model"]
        sale.total_amount = total
        sale.invoice_discount = invoice_discount
        sale.store_profit_percent = money(data.get("store_profit_percent") or 0)
        sale.sale_datetime = data["sale_datetime"]
        sale.payment_type = data.get("payment_type") or Sale.PaymentType.CASH
        sale.status = data.get("status") or Sale.Status.ACTIVE
        sale.down_payment = down_payment
        sale.notes = (data.get("notes") or "").strip()
        if data.get("attachment") is not None:
            sale.attachment = data["attachment"]
        if data.get("clear_attachment"):
            sale.attachment = None
        sale.save()
        sale.items.all().delete()
        for item in items:
            SaleItem.objects.create(sale=sale, **item)

        if not has_payments and data.get("installment_count") is not None:
            sale.installments.all().delete()
            if sale.payment_type == Sale.PaymentType.INSTALLMENT and int(data["installment_count"]) > 0:
                build_installments(
                    sale,
                    int(data["installment_count"]),
                    data.get("first_due_date") or add_jalali_months(sale.sale_datetime.date(), 1),
                )
        if has_payments:
            # مبلغ کل و پرداخت‌ها نباید ناسازگار شوند
            paid = sale_collected(sale)
            if paid > total + CENT:
                raise LedgerError("مبلغ جدید از مجموع پرداخت‌های ثبت‌شده کمتر است.")
        recalculate_commission(sale)
        audit("sale", sale.pk, "update", old, _json_sale(sale), AuditLog.Source.MANUAL, actor)
    return sale


def change_sale_status(sale: Sale, new_status: str, *, actor: str = "کاربر محلی") -> Sale:
    if new_status not in Sale.Status.values:
        raise LedgerError("وضعیت فروش معتبر نیست.")
    ensure_period_open(sale.sale_datetime)
    with transaction.atomic():
        before = _json_sale(sale)
        sale.status = new_status
        sale.save(update_fields=["status", "updated_at"])
        recalculate_commission(sale)
        audit("sale", sale.pk, f"status:{new_status}", before, _json_sale(sale), actor=actor)
    return sale


def duplicate_payment_exists(
    customer: Customer,
    amount: Decimal,
    paid_at: datetime,
    method: str,
    sale: Sale | None,
    reference: str = "",
) -> Payment | None:
    amount = money(amount)
    start = paid_at - timedelta(minutes=5)
    end = paid_at + timedelta(minutes=5)
    query = Payment.objects.filter(
        customer=customer,
        amount=amount,
        method=method,
        paid_at__range=(start, end),
        is_void=False,
    )
    if sale:
        query = query.filter(sale=sale)
    # شماره پیگیری برای تشخیص تکرار شرط نیست؛ ممکن است یکی از دو ثبت آن را نداشته باشد.
    return query.first()


def allocate_payment(payment: Payment, manual: dict[int, Decimal] | None = None) -> Decimal:
    """تخصیص پرداخت به اقساط؛ خودکار از قدیمی‌ترین یا دستی. بیشتر از مبلغ پرداخت نمی‌شود."""
    if payment.is_void:
        return Decimal("0.00")
    if not payment.sale_id:
        return Decimal("0.00")
    if manual:
        total_manual = sum((money(value) for value in manual.values()), Decimal("0.00"))
        if total_manual > payment.amount + CENT:
            raise LedgerError("جمع تخصیص دستی از مبلغ پرداخت بیشتر است.")
        if payment.allocations.exists():
            payment.allocations.all().delete()
        for installment_id, value in manual.items():
            value = money(value)
            if value <= 0:
                continue
            try:
                installment = Installment.objects.get(pk=installment_id, sale=payment.sale)
            except Installment.DoesNotExist as exc:
                raise LedgerError("قسط انتخاب‌شده متعلق به این فروش نیست.") from exc
            if value > installment.remaining_amount + CENT:
                raise LedgerError("مبلغ تخصیص از مانده قسط بیشتر است.")
            InstallmentAllocation.objects.create(
                payment=payment, installment=installment, amount=value
            )
        return total_manual

    remaining = payment.amount
    for installment in payment.sale.installments.select_for_update():
        if remaining <= 0:
            break
        space = installment.remaining_amount
        if space <= 0:
            continue
        value = min(space, remaining)
        if value > 0:
            InstallmentAllocation.objects.create(
                payment=payment, installment=installment, amount=money(value)
            )
            remaining -= value
    return payment.amount - remaining


def create_payment(
    data: dict,
    *,
    actor: str = "کاربر محلی",
    source: str = AuditLog.Source.MANUAL,
    confirm_duplicate: bool = False,
    confirm_overpay: bool = False,
    manual_allocations: dict[int, Decimal] | None = None,
) -> Payment:
    customer = data["customer"]
    sale = data.get("sale")
    amount = money(data["amount"])
    paid_at = data["paid_at"]
    method = data.get("method") or Payment.Method.CASH
    if amount <= 0:
        raise LedgerError("مبلغ پرداخت باید بزرگ‌تر از صفر باشد.")
    if sale and sale.customer_id != customer.pk:
        raise LedgerError("فروش انتخاب‌شده متعلق به این مشتری نیست.")
    if sale and sale.status == Sale.Status.RETURNED:
        raise LedgerError("برای فروش برگشت‌خورده نمی‌توان پرداخت ثبت کرد.")
    ensure_period_open(paid_at)
    duplicate = duplicate_payment_exists(
        customer, amount, paid_at, method, sale, data.get("reference") or ""
    )
    if duplicate and not confirm_duplicate:
        raise DuplicatePaymentError(
            "پرداخت مشابهی در ۵ دقیقه اخیر ثبت شده است؛ برای جلوگیری از دوباره‌شماری تأیید کنید."
        )
    if sale and amount > sale.remaining_amount + CENT and not confirm_overpay:
        raise LedgerError("مبلغ پرداخت از مانده فروش بیشتر است؛ برای ثبت به‌عنوان اضافه‌پرداخت تأیید کنید.")

    with transaction.atomic():
        payment = Payment.objects.create(
            customer=customer,
            sale=sale,
            amount=amount,
            paid_at=paid_at,
            method=method,
            pos=data.get("pos"),
            pos_name=(data.get("pos_name") or (data["pos"].name if data.get("pos") else "")).strip(),
            reference=(data.get("reference") or "").strip(),
            note=(data.get("note") or "").strip(),
            receipt=data.get("receipt"),
            source_import_page=data.get("source_import_page"),
            duplicate_confirmed=bool(duplicate and confirm_duplicate),
        )
        allocate_payment(payment, manual_allocations)
        if sale:
            recalculate_commission(sale)
        audit("payment", payment.pk, "create", None, _json_payment(payment), source, actor)
    return payment


def update_payment(payment: Payment, data: dict, *, actor: str = "کاربر محلی") -> Payment:
    if payment.is_void:
        raise LedgerError("پرداخت برگشت‌خورده قابل ویرایش نیست.")
    amount = money(data["amount"])
    if amount <= 0:
        raise LedgerError("مبلغ پرداخت باید بزرگ‌تر از صفر باشد.")
    ensure_period_open(payment.paid_at)
    ensure_period_open(data.get("paid_at"))
    if payment.allocations.aggregate(total=Sum("amount"))["total"] and amount < payment.allocated_amount:
        raise LedgerError("مبلغ جدید از مبلغ تخصیص‌یافته به اقساط کمتر است.")
    with transaction.atomic():
        before = _json_payment(payment)
        payment.amount = amount
        payment.paid_at = data["paid_at"]
        payment.method = data["method"]
        payment.pos = data.get("pos")
        payment.pos_name = (data.get("pos_name") or (data["pos"].name if data.get("pos") else "")).strip()
        payment.reference = (data.get("reference") or "").strip()
        payment.note = (data.get("note") or "").strip()
        if data.get("receipt") is not None:
            payment.receipt = data["receipt"]
        payment.save()
        if payment.sale_id:
            payment.allocations.all().delete()
            allocate_payment(payment)
            recalculate_commission(payment.sale)
        audit("payment", payment.pk, "update", before, _json_payment(payment), actor=actor)
    return payment


def void_payment(payment: Payment, *, actor: str = "کاربر محلی") -> Payment:
    ensure_period_open(payment.paid_at)
    with transaction.atomic():
        before = _json_payment(payment)
        payment.is_void = True
        payment.allocations.all().delete()
        payment.save(update_fields=["is_void", "updated_at"])
        if payment.sale_id:
            recalculate_commission(payment.sale)
        audit("payment", payment.pk, "void", before, _json_payment(payment), actor=actor)
    return payment


def link_payment(payment: Payment, sale: Sale, *, actor: str = "کاربر محلی") -> Payment:
    if payment.sale_id:
        raise LedgerError("این پرداخت قبلاً به یک فروش متصل شده است.")
    if payment.customer_id != sale.customer_id:
        raise LedgerError("مشتری پرداخت و فروش یکسان نیست.")
    if payment.is_void:
        raise LedgerError("پرداخت برگشت‌خورده قابل اتصال نیست.")
    with transaction.atomic():
        before = _json_payment(payment)
        payment.sale = sale
        payment.save(update_fields=["sale", "updated_at"])
        allocate_payment(payment)
        recalculate_commission(sale)
        audit("payment", payment.pk, "link", before, _json_payment(payment), actor=actor)
    return payment


def installment_status(installment: Installment) -> str:
    if installment.remaining_amount <= 0:
        return "paid"
    if installment.due_date < timezone.localdate():
        return "overdue"
    if installment.paid_amount > 0:
        return "partial"
    return "pending"


def _json_my_installment(item: MyInstallment) -> dict:
    return {
        "id": item.pk,
        "title": item.title,
        "creditor": item.creditor,
        "amount": str(item.amount),
        "paid_amount": str(item.paid_amount),
        "due_date": item.due_date.isoformat(),
        "status": item.status,
    }


def create_my_installments(rows: list[dict], *, actor: str = "کاربر محلی") -> list[MyInstallment]:
    """اقساط خودم را ثبت می‌کند؛ هر ردیف یک قسط مستقل با سررسید خودش است."""
    if not rows:
        raise LedgerError("اطلاعات قسط خالی است.")
    created: list[MyInstallment] = []
    with transaction.atomic():
        for row in rows:
            amount = money(row["amount"])
            if amount <= 0:
                raise LedgerError("مبلغ قسط باید بزرگ‌تر از صفر باشد.")
            item = MyInstallment.objects.create(
                title=row["title"],
                creditor=row.get("creditor", ""),
                amount=amount,
                paid_amount=Decimal("0.00"),
                due_date=row["due_date"],
                note=row.get("note", ""),
            )
            audit("my_installment", item.pk, "create", None, _json_my_installment(item), actor=actor)
            created.append(item)
    return created


def pay_my_installment(
    item: MyInstallment,
    *,
    amount: Decimal | None = None,
    paid_on: date | None = None,
    actor: str = "کاربر محلی",
) -> MyInstallment:
    remaining = item.remaining_amount
    if remaining <= 0:
        raise LedgerError("این قسط قبلاً پرداخت شده است.")
    value = money(amount) if amount is not None else remaining
    if value <= 0:
        raise LedgerError("مبلغ پرداخت باید بزرگ‌تر از صفر باشد.")
    if value > remaining + CENT:
        raise LedgerError("مبلغ پرداخت از مانده قسط بیشتر است.")
    with transaction.atomic():
        before = _json_my_installment(item)
        item.paid_amount = money(item.paid_amount + value)
        item.paid_date = paid_on or timezone.localdate()
        item.status = (
            MyInstallment.Status.PAID
            if item.remaining_amount <= 0
            else MyInstallment.Status.OPEN
        )
        item.save(update_fields=["paid_amount", "paid_date", "status", "updated_at"])
        audit("my_installment", item.pk, "pay", before, _json_my_installment(item), actor=actor)
    return item


def reset_my_installment(item: MyInstallment, *, actor: str = "کاربر محلی") -> MyInstallment:
    if item.paid_amount <= 0:
        raise LedgerError("این قسط پرداختی ندارد.")
    with transaction.atomic():
        before = _json_my_installment(item)
        item.paid_amount = Decimal("0.00")
        item.paid_date = None
        item.status = MyInstallment.Status.OPEN
        item.save(update_fields=["paid_amount", "paid_date", "status", "updated_at"])
        audit("my_installment", item.pk, "reset", before, _json_my_installment(item), actor=actor)
    return item


def my_installment_totals() -> dict:
    today = timezone.localdate()
    open_items = MyInstallment.objects.filter(status=MyInstallment.Status.OPEN)
    open_total = sum(
        (item.remaining_amount for item in open_items), Decimal("0.00")
    )
    overdue = [item for item in open_items if item.due_date < today]
    return {
        "open_total": money(open_total),
        "open_count": len(list(open_items)),
        "overdue_total": money(sum((item.remaining_amount for item in overdue), Decimal("0.00"))),
        "overdue_count": len(overdue),
        "next_due": min((item.due_date for item in open_items), default=None),
    }


def _json_cheque(cheque: Cheque) -> dict:
    return {
        "id": cheque.pk,
        "customer": cheque.customer.name,
        "amount": str(cheque.amount),
        "number": cheque.number,
        "bank_name": cheque.bank_name,
        "due_date": cheque.due_date.isoformat(),
        "status": cheque.status,
        "deposited_date": cheque.deposited_date.isoformat() if cheque.deposited_date else "",
        "payment_id": cheque.payment_id,
    }


def create_cheque(data: dict, *, actor: str = "کاربر محلی") -> Cheque:
    amount = money(data["amount"])
    if amount <= 0:
        raise LedgerError("مبلغ چک باید بزرگ‌تر از صفر باشد.")
    if not (data.get("number") or "").strip():
        raise LedgerError("شماره چک را وارد کنید.")
    if data.get("sale") and data["sale"].customer_id != data["customer"].pk:
        raise LedgerError("فروش انتخاب‌شده متعلق به این مشتری نیست.")
    pos = data.get("pos")
    with transaction.atomic():
        cheque = Cheque.objects.create(
            customer=data["customer"],
            sale=data.get("sale"),
            amount=amount,
            number=data["number"].strip(),
            bank_name=(data.get("bank_name") or "").strip(),
            due_date=data["due_date"],
            status=Cheque.Status.RECEIVED,
            pos=pos,
            pos_name=(data.get("pos_name") or (pos.name if pos else "")).strip(),
            note=(data.get("note") or "").strip(),
        )
        audit("cheque", cheque.pk, "create", None, _json_cheque(cheque), actor=actor)
    return cheque


def deposit_cheque(
    cheque: Cheque, *, deposited_on: date | None = None, actor: str = "کاربر محلی"
) -> Cheque:
    """چک دریافتی را به پول واریزشده به حساب تبدیل می‌کند (یک پرداخت واقعی می‌سازد)."""
    if cheque.status == Cheque.Status.DEPOSITED:
        raise LedgerError("این چک قبلاً واریز شده است.")
    if cheque.status == Cheque.Status.BOUNCED:
        raise LedgerError("چک برگشتی قابل واریز نیست.")
    day = deposited_on or timezone.localdate()
    with transaction.atomic():
        before = _json_cheque(cheque)
        payment = create_payment(
            {
                "customer": cheque.customer,
                "sale": cheque.sale,
                "amount": cheque.amount,
                "paid_at": timezone.make_aware(datetime.combine(day, time(12, 0))),
                "method": Payment.Method.CHEQUE,
                "pos": cheque.pos,
                "pos_name": cheque.pos_name,
                "reference": cheque.number,
                "note": f"واریز چک {cheque.bank_name} {cheque.number}".strip(),
            },
            actor=actor,
            confirm_duplicate=True,
            confirm_overpay=True,
        )
        cheque.payment = payment
        cheque.status = Cheque.Status.DEPOSITED
        cheque.deposited_date = day
        cheque.save(update_fields=["payment", "status", "deposited_date", "updated_at"])
        audit("cheque", cheque.pk, "deposit", before, _json_cheque(cheque), actor=actor)
    return cheque


def undo_cheque_deposit(cheque: Cheque, *, actor: str = "کاربر محلی") -> Cheque:
    if cheque.status != Cheque.Status.DEPOSITED:
        raise LedgerError("این چک واریز نشده است.")
    with transaction.atomic():
        before = _json_cheque(cheque)
        if cheque.payment_id and not cheque.payment.is_void:
            void_payment(cheque.payment, actor=actor)
        cheque.payment = None
        cheque.status = Cheque.Status.RECEIVED
        cheque.deposited_date = None
        cheque.save(update_fields=["payment", "status", "deposited_date", "updated_at"])
        audit("cheque", cheque.pk, "undo_deposit", before, _json_cheque(cheque), actor=actor)
    return cheque


def bounce_cheque(cheque: Cheque, *, actor: str = "کاربر محلی") -> Cheque:
    if cheque.status == Cheque.Status.BOUNCED:
        raise LedgerError("این چک قبلاً برگشتی ثبت شده است.")
    if cheque.status == Cheque.Status.DEPOSITED:
        raise LedgerError("ابتدا واریز چک را لغو کنید، سپس برگشتی ثبت کنید.")
    with transaction.atomic():
        before = _json_cheque(cheque)
        cheque.status = Cheque.Status.BOUNCED
        cheque.save(update_fields=["status", "updated_at"])
        audit("cheque", cheque.pk, "bounce", before, _json_cheque(cheque), actor=actor)
    return cheque


def cheque_totals() -> dict:
    today = timezone.localdate()
    received = Cheque.objects.filter(status=Cheque.Status.RECEIVED)
    deposited = Cheque.objects.filter(status=Cheque.Status.DEPOSITED)
    bounced = Cheque.objects.filter(status=Cheque.Status.BOUNCED)
    due = [item for item in received if item.due_date <= today]
    return {
        "received_total": money(sum((item.amount for item in received), Decimal("0.00"))),
        "received_count": len(list(received)),
        "due_total": money(sum((item.amount for item in due), Decimal("0.00"))),
        "due_count": len(due),
        "deposited_total": money(sum((item.amount for item in deposited), Decimal("0.00"))),
        "bounced_total": money(sum((item.amount for item in bounced), Decimal("0.00"))),
    }


def merge_customers(source: Customer, target: Customer, *, actor: str = "کاربر محلی") -> dict:
    """ادغام دو مشتری تکراری؛ همه فروش‌ها، پرداخت‌ها، چک‌ها و ردیف‌های ورود منتقل می‌شوند."""
    if source.pk == target.pk:
        raise LedgerError("مشتری مبدأ و مقصد نباید یکی باشند.")
    if source.is_deleted or target.is_deleted:
        raise LedgerError("مشتری حذف‌شده قابل ادغام نیست.")
    counts = {
        "sales": source.sales.count(),
        "payments": source.payments.count(),
        "cheques": Cheque.objects.filter(customer=source).count(),
        "import_rows": ImportRow.objects.filter(customer=source).count(),
    }
    with transaction.atomic():
        Sale.objects.filter(customer=source).update(customer=target)
        Payment.objects.filter(customer=source).update(customer=target)
        Cheque.objects.filter(customer=source).update(customer=target)
        ImportRow.objects.filter(customer=source).update(customer=target)
        note = f"ادغام‌شده در «{target.name}»"
        source.note = (source.note + " | " if source.note else "") + note
        source.is_deleted = True
        source.save(update_fields=["name", "name_norm", "note", "is_deleted", "updated_at"])
        audit(
            "customer",
            target.pk,
            "merge",
            {"source_id": source.pk, "source_name": source.name},
            {"target_id": target.pk, "target_name": target.name, "counts": counts},
            actor=actor,
        )
    return counts


def move_to_trash(entity: str, obj, *, actor: str = "کاربر محلی") -> TrashEntry:
    """حذف نرم با ثبت در سطل بازیافت."""
    if entity == TrashEntry.Entity.CUSTOMER:
        if obj.sales.exists() or obj.payments.exists():
            raise LedgerError(
                "این مشتری فروش یا پرداخت دارد؛ حذف مجاز نیست. اگر تکراری است از «ادغام مشتری» استفاده کنید."
            )
        obj.is_deleted = True
        obj.save(update_fields=["is_deleted", "updated_at"])
        label = obj.name
        payload = {"name": obj.name, "phone": obj.phone, "address": obj.address, "note": obj.note}
    elif entity == TrashEntry.Entity.PRODUCT:
        obj.is_deleted = True
        obj.save(update_fields=["is_deleted", "updated_at"])
        label = obj.name
        payload = {"name": obj.name, "model": obj.model, "default_price": str(obj.default_price)}
    else:
        raise LedgerError("نوع رکورد برای سطل بازیافت پشتیبانی نمی‌شود.")
    entry = TrashEntry.objects.create(
        entity=entity, object_id=obj.pk, label=label, payload=payload
    )
    audit(entity, obj.pk, "trash", None, {"trash_id": entry.pk, "label": label}, actor=actor)
    return entry


def restore_from_trash(entry: TrashEntry, *, actor: str = "کاربر محلی") -> None:
    if entry.restored_at:
        raise LedgerError("این مورد قبلاً بازگردانده شده است.")
    if entry.is_expired:
        raise LedgerError("بازه ۳۰ روزه این مورد گذشته است.")
    model = Customer if entry.entity == TrashEntry.Entity.CUSTOMER else Product
    obj = model.objects.filter(pk=entry.object_id).first()
    if not obj:
        raise LedgerError("رکورد اصلی پیدا نشد.")
    with transaction.atomic():
        obj.is_deleted = False
        obj.save(update_fields=["is_deleted", "updated_at"])
        entry.restored_at = timezone.now()
        entry.save(update_fields=["restored_at"])
        audit(entry.entity, entry.object_id, "restore", {"trash_id": entry.pk}, None, actor=actor)


def purge_expired_trash() -> int:
    """فقط سابقه سطل بازیافت را پاک می‌کند؛ رکوردهای حذف‌شده و روابط مالی دست نمی‌خورند."""
    limit = timezone.now() - timedelta(days=TrashEntry.RETENTION_DAYS)
    old = TrashEntry.objects.filter(deleted_at__lt=limit, restored_at__isnull=True)
    count = old.count()
    old.delete()
    return count


def day_close_lines(day, reported: dict[str, Decimal] | None = None) -> list[dict]:
    """مقایسه جمع برگه ته‌جمع با پرداخت‌های ثبت‌شده، به تفکیک نام پوز."""
    reported = reported or {}
    actual_rows = (
        Payment.objects.filter(paid_at__date=day, is_void=False)
        .values("pos_name")
        .annotate(total=Sum("amount"))
    )
    actual = {
        (row["pos_name"] or "بدون پوز"): money(row["total"]) for row in actual_rows
    }
    names = list(dict.fromkeys(list(reported.keys()) + list(actual.keys())))
    lines = []
    for name in names:
        reported_value = money(reported.get(name) or 0)
        actual_value = money(actual.get(name) or 0)
        lines.append(
            {
                "name": name,
                "reported": str(reported_value),
                "actual": str(actual_value),
                "difference": str(money(actual_value - reported_value)),
            }
        )
    return lines


def save_day_close(day, reported: dict[str, Decimal], *, note: str = "", actor: str = "کاربر محلی") -> DayClose:
    lines = day_close_lines(day, reported)
    total_reported = money(sum(money(reported.get(line["name"]) or 0) for line in lines))
    total_actual = money(sum(money(line["actual"]) for line in lines))
    with transaction.atomic():
        obj, _ = DayClose.objects.update_or_create(
            close_date=day,
            defaults={
                "lines": lines,
                "total_reported": total_reported,
                "total_actual": total_actual,
                "difference": money(total_actual - total_reported),
                "note": note,
            },
        )
        audit(
            "day_close",
            obj.pk,
            "save",
            None,
            {"date": day.isoformat(), "reported": str(total_reported), "actual": str(total_actual)},
            actor=actor,
        )
    return obj


def customer_totals(customer: Customer) -> dict:
    sales = customer.sales.exclude(status=Sale.Status.RETURNED).aggregate(
        total=Sum("total_amount")
    )["total"] or Decimal("0.00")
    payments = customer.payments.filter(is_void=False).aggregate(total=Sum("amount"))[
        "total"
    ] or Decimal("0.00")
    return {
        "total_sales": money(sales),
        "total_paid": money(payments),
        "balance": money(Decimal(str(sales)) - Decimal(str(payments))),
    }


def commission_payout_reminders(today: date | None = None, months_back: int = 12) -> list[dict]:
    """پورسانت هر ماه با تأخیر دو ماه (اول ماه دوم بعد) قابل دریافت است."""
    today = today or timezone.localdate()
    today_j = to_jalali_date(today)
    assert today_j is not None
    reminders: list[dict] = []
    for offset in range(months_back):
        total = today_j.year * 12 + (today_j.month - 1) - offset
        year, month = total // 12, total % 12 + 1
        start = first_day_of_jalali_month(year, month)
        next_total = total + 1
        end = first_day_of_jalali_month(next_total // 12, next_total % 12 + 1)
        sales = Sale.objects.filter(
            sale_datetime__date__gte=start, sale_datetime__date__lt=end
        ).exclude(status=Sale.Status.RETURNED)
        earned = sum((sale.net_commission for sale in sales), Decimal("0.00"))
        settled = (
            CommissionSettlement.objects.filter(period_year=year, period_month=month).aggregate(
                total=Sum("amount")
            )["total"]
            or Decimal("0.00")
        )
        balance = money(earned - settled)
        if balance <= 0:
            continue
        due = commission_payout_date(start)
        year_label = format_jalali(start).split("/")[0]
        reminders.append(
            {
                "year": year,
                "month": month,
                "label": f"{MONTHS[month - 1]} {year_label}",
                "earned": money(earned),
                "settled": money(settled),
                "amount": balance,
                "due_date": due,
                "ready": bool(due and due <= today),
            }
        )
    return sorted(reminders, key=lambda item: (not item["ready"], item["due_date"]))


def commission_totals() -> dict:
    sales = Sale.objects.all()
    earned = sum((sale.net_commission for sale in sales), Decimal("0.00"))
    returned = sum((sale.commission_reversed for sale in sales), Decimal("0.00"))
    settled = CommissionSettlement.objects.aggregate(total=Sum("amount"))["total"] or Decimal(
        "0.00"
    )
    return {
        "earned": money(earned + returned),
        "reversed": money(returned),
        "net": money(earned),
        "settled": money(settled),
        "payable": money(earned - Decimal(str(settled))),
    }


def sale_duplicate_warning(
    *,
    customer_id: int | None,
    customer_name: str,
    amount: Decimal | None,
    parsed_date: date | None,
    kind: str,
    sale_id: int | None = None,
    payment_id: int | None = None,
) -> str:
    if not amount or not parsed_date:
        return ""
    amount = money(amount)
    if kind == ImportRow.Kind.SALE:
        query = Sale.objects.filter(
            total_amount=amount,
            sale_datetime__date=parsed_date,
            status__in=[Sale.Status.ACTIVE, Sale.Status.CORRECTED],
        )
        if customer_id:
            query = query.filter(customer_id=customer_id)
        elif customer_name:
            query = query.filter(customer__name__iexact=customer_name.strip())
        found = query.exclude(pk=sale_id).first()
        return f"فروش مشابه با مبلغ {amount} در همین تاریخ وجود دارد." if found else ""
    query = Payment.objects.filter(
        amount=amount, paid_at__date=parsed_date, is_void=False
    )
    if customer_id:
        query = query.filter(customer_id=customer_id)
    elif customer_name:
        query = query.filter(customer__name__iexact=customer_name.strip())
    found = query.exclude(pk=payment_id).first()
    return f"پرداخت مشابه با مبلغ {amount} در همین تاریخ وجود دارد." if found else ""


def parse_amount_text(text: str | None) -> tuple[Decimal | None, str, str]:
    """(مبلغ، واحد، دلیل ابهام) — هرگز مبلغ مبهم را حدس نمی‌زند."""
    raw = normalize_digits(str(text or ""))
    if not raw.strip():
        return None, "", "مبلغ خالی است"
    currency = "rial" if "ریال" in raw else "toman" if ("تومان" in raw or "تومن" in raw) else ""
    compact = re.sub(r"[٬,،\s]|تومان|تومن|ریال", "", raw)
    million = bool(re.search(r"میلیون|ملیون|م$", compact))
    billion = "میلیارد" in compact
    thousand = bool(re.search(r"هزار|ه$", compact))
    match = re.search(r"\d+(?:[./]\d+)?", compact)
    if not match:
        return None, currency, "عدد مبلغ پیدا نشد"
    numeric = match.group(0)
    if "/" in numeric or "." in numeric:
        whole, fraction = re.split(r"[./]", numeric, maxsplit=1)
        if len(fraction) == 3 and len(whole) <= 2:
            return None, currency, "شکل مبلغ (مثل ۲/۵۰۰) مبهم است"
        try:
            value = Decimal(f"{whole}.{fraction}")
        except Exception:
            return None, currency, "مبلغ قابل خواندن نبود"
    else:
        try:
            value = Decimal(numeric)
        except Exception:
            return None, currency, "مبلغ قابل خواندن نبود"
    if billion:
        value *= Decimal("1000000000")
    elif million:
        value *= Decimal("1000000")
    elif thousand:
        value *= Decimal("1000")
    return money(value), currency, ""


def convert_currency(amount: Decimal | None, source: str, target: str) -> Decimal | None:
    if amount is None:
        return None
    if source and target and source != target:
        if source == "rial" and target == "toman":
            return money(amount / Decimal("10"))
        if source == "toman" and target == "rial":
            return money(amount * Decimal("10"))
    return money(amount)


def anomalies() -> list[dict]:
    settings = AppSettings.load()
    results: list[dict] = []
    unlinked = Payment.objects.filter(sale__isnull=True, is_void=False).count()
    if unlinked:
        results.append(
            {
                "kind": "unlinked_payment",
                "title": "پرداخت بدون فروش متصل",
                "detail": f"{unlinked} پرداخت به فروشی متصل نیست.",
                "link": "/payments/?unlinked=1",
            }
        )
    for sale in Sale.objects.filter(payment_type=Sale.PaymentType.INSTALLMENT).exclude(
        status=Sale.Status.RETURNED
    ):
        total = sum((item.amount for item in sale.installments.all()), Decimal("0.00"))
        expected = sale.total_amount - sale.down_payment
        if not sale.installments.exists():
            results.append(
                {
                    "kind": "missing_installments",
                    "title": "فروش اقساطی بدون جدول",
                    "detail": f"{sale.product_name} برای {sale.customer.name} جدول اقساط ندارد.",
                    "link": f"/sales/{sale.pk}/",
                }
            )
        elif total != expected:
            results.append(
                {
                    "kind": "installment_mismatch",
                    "title": "ناسازگاری جمع اقساط",
                    "detail": f"جمع اقساط {total} با مانده {expected} برای {sale.customer.name} برابر نیست.",
                    "link": f"/sales/{sale.pk}/",
                }
            )
    overdue = (
        Installment.objects.filter(due_date__lt=timezone.localdate())
        .exclude(sale__status=Sale.Status.RETURNED)
        .annotate(paid=Sum("allocations__amount"))
        .filter(Q(paid__isnull=True) | Q(paid__lt=F("amount")))
    )
    overdue_count = sum(1 for item in overdue if item.remaining_amount > 0)
    if overdue_count:
        results.append(
            {
                "kind": "overdue",
                "title": "اقساط معوق",
                "detail": f"{overdue_count} قسط سررسیدگذشته پرداخت نشده است.",
                "link": "/installments/?status=overdue",
            }
        )
    seen: dict[tuple, Payment] = {}
    for payment in Payment.objects.filter(is_void=False).order_by("paid_at"):
        key = (payment.customer_id, payment.amount, payment.paid_at.date())
        other = seen.get(key)
        if other and abs((payment.paid_at - other.paid_at).total_seconds()) <= 600:
            results.append(
                {
                    "kind": "duplicate_payment",
                    "title": "احتمال پرداخت تکراری",
                    "detail": f"دو پرداخت {payment.amount} برای {payment.customer.name} نزدیک به هم ثبت شده‌اند.",
                    "link": f"/payments/?customer={payment.customer_id}",
                }
            )
        seen[key] = payment
    return results
