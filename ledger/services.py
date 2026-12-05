from __future__ import annotations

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
    to_jalali_date,
)
from .textnorm import name_key, normalize_text
from .models import (
    CASH_PAYMENT_NOTE,
    DOWN_PAYMENT_NOTE,
    AppSettings,
    AuditLog,
    Cheque,
    CommissionPayout,
    CommissionPayoutLine,
    CommissionSettlement,
    Customer,
    DayClose,
    MyInstallment,
    PeriodLock,
    TrashEntry,
    ImportRow,
    Installment,
    InstallmentAllocation,
    MoneyMovement,
    Payment,
        Product,
    Sale,
    SaleItem,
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


def is_friday(when) -> bool:
    """روز جمعه بر اساس تقویم شمسی، نه روز هفتهٔ میلادی."""
    if when is None:
        return False
    jdate = to_jalali_date(when)
    return bool(jdate is not None and jdate.weekday() == 6)


def self_friday_rate(settings: AppSettings) -> Decimal:
    """نرخ پورسانت فروش خودم (پیش‌فرض ۳٪) — مستقل از روز هفته."""
    return money(settings.commission_self)


def own_weekday_rate(settings: AppSettings) -> Decimal:
    """نرخ پورسانت فروش همکارها (پیش‌فرض ۱٪) — مستقل از روز هفته."""
    return money(settings.commission_normal)


def commission_rate(settings: AppSettings, is_self: bool, when=None) -> Decimal:
    """نرخ پورسانت فقط بر اساس فروشندهٔ فاکتور است، نه روز هفته.

    - فروش خودم (هر روز، حتی جمعه): درصد پورسانت خودم (پیش‌فرض ۳٪).
    - فروش هر همکار (فروشندهٔ غیر خودم): درصد پایه (پیش‌فرض ۱٪).

    `when` فقط برای سازگاری با فراخوانی‌های قبلی پذیرفته می‌شود و اثری ندارد.
    """
    if is_self:
        return money(settings.commission_self)
    return money(settings.commission_normal)


def commission_rule_label(settings: AppSettings, is_self: bool, when=None) -> str:
    """توضیح خوانای قانونی که برای این فروش اعمال شده؛ روی فاکتور ذخیره می‌شود."""
    return "فروش خودم" if is_self else "فروش همکار"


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
        "invoice_number": sale.invoice_number,
        "operating_mode": sale.operating_mode,
        "commission_rule": sale.commission_reason,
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


def trust_movement_summary(account) -> dict:
    """مانده هر شخص در حساب امانی و تفکیک مطالبات بر اساس دسته.

    ردیف‌های «نیازمند تأیید» در ماندهٔ قطعی حساب نمی‌شوند و جدا گزارش می‌شوند.
    """
    total_in = Decimal("0.00")
    total_out = Decimal("0.00")
    total_debt = Decimal("0.00")
    total_paid = Decimal("0.00")
    review_total = Decimal("0.00")
    categories: dict[str, dict] = {}
    rows: dict[str, dict] = {}
    movements = account.movements.select_related("person").order_by(
        "movement_date", "pk"
    )
    for movement in movements:
        row = rows.setdefault(
            movement.person_key,
            {
                "key": movement.person_key,
                "label": movement.person_label,
                "in_total": Decimal("0.00"),
                "out_total": Decimal("0.00"),
                "debt_total": Decimal("0.00"),
                "paid_total": Decimal("0.00"),
                "review_total": Decimal("0.00"),
            },
        )
        direction = movement.direction
        if movement.needs_review and direction == MoneyMovement.Direction.DEBT:
            row["review_total"] += movement.amount
            review_total += movement.amount
        elif direction == MoneyMovement.Direction.IN:
            row["in_total"] += movement.amount
            total_in += movement.amount
        elif direction == MoneyMovement.Direction.OUT:
            row["out_total"] += movement.amount
            total_out += movement.amount
        elif direction == MoneyMovement.Direction.DEBT:
            row["debt_total"] += movement.amount
            total_debt += movement.amount
        elif direction == MoneyMovement.Direction.PAID:
            row["paid_total"] += movement.amount
            total_paid += movement.amount
        if direction in (MoneyMovement.Direction.DEBT, MoneyMovement.Direction.PAID):
            bucket = categories.setdefault(
                movement.category,
                {"key": movement.category, "label": movement.get_category_display(),
                 "debt": Decimal("0.00"), "paid": Decimal("0.00")},
            )
            if direction == MoneyMovement.Direction.DEBT:
                bucket["debt"] += movement.amount
            else:
                bucket["paid"] += movement.amount
    balances = []
    for row in rows.values():
        for key in ("in_total", "out_total", "debt_total", "paid_total", "review_total"):
            row[key] = money(row[key])
        row["balance"] = money(row["in_total"] - row["out_total"])
        row["debt_balance"] = money(row["debt_total"] - row["paid_total"])
        balances.append(row)
    balances.sort(
        key=lambda item: (-item["debt_balance"], -item["balance"], item["label"])
    )
    category_rows = sorted(categories.values(), key=lambda item: -item["debt"])
    for item in category_rows:
        item["debt"] = money(item["debt"])
        item["paid"] = money(item["paid"])
        item["balance"] = money(item["debt"] - item["paid"])
    return {
        "in_total": money(total_in),
        "out_total": money(total_out),
        "balance": money(total_in - total_out),
        "debt_total": money(total_debt),
        "paid_total": money(total_paid),
        "owed": money(total_debt - total_paid),
        "review_total": money(review_total),
        "categories": category_rows,
        "people": len(balances),
        "balances": balances,
        "negative": [row for row in balances if row["balance"] < 0],
        "debtors": [row for row in balances if row["debt_balance"] > 0],
        "review": [row for row in balances if row["review_total"] > 0],
    }


def record_trust_movement(
    account,
    *,
    direction,
    person=None,
    person_name: str = "",
    amount,
    method,
    movement_date: date | None = None,
    reference: str = "",
    note: str = "",
    category: str = MoneyMovement.Category.OTHER,
    needs_review: bool = False,
) -> MoneyMovement:
    """ثبت واریز مشتری یا انتقال از حساب امانی، با ثبت در تاریخچه تغییرات."""
    amount = money(amount)
    if amount <= 0:
        raise LedgerError("مبلغ باید بیشتر از صفر باشد.")
    person_name = (person_name or "").strip()
    if not person and not person_name:
        raise LedgerError(
            "برای هر واریز یا انتقال، مشتری را انتخاب کنید یا نامش را بنویسید."
        )
    if direction not in set(MoneyMovement.Direction.values):
        raise LedgerError("نوع حرکت (واریز یا انتقال) معتبر نیست.")
    if method not in set(MoneyMovement.Method.values):
        raise LedgerError("روش پرداخت / دریافت معتبر نیست.")
    with transaction.atomic():
        movement = MoneyMovement.objects.create(
            account=account,
            direction=direction,
            person=person,
            person_name="" if person else person_name,
            amount=amount,
            method=method,
            movement_date=movement_date or timezone.localdate(),
            reference=(reference or "").strip(),
            note=(note or "").strip(),
            category=category if category in set(MoneyMovement.Category.values) else MoneyMovement.Category.OTHER,
            needs_review=bool(needs_review),
        )
        audit(
            "money_movement",
            movement.pk,
            "create",
            None,
            {
                "direction": movement.direction,
                "person": movement.person_label,
                "amount": str(movement.amount),
                "method": movement.method,
                "date": str(movement.movement_date),
            },
        )
    return movement


def delete_trust_movement(movement) -> None:
    """حذف اشتباه‌های حساب امانی با ثبت قبلی در تاریخچه تغییرات."""
    with transaction.atomic():
        audit(
            "money_movement",
            movement.pk,
            "delete",
            {
                "direction": movement.direction,
                "person": movement.person_label,
                "amount": str(movement.amount),
                "date": str(movement.movement_date),
            },
            None,
        )
        movement.delete()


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
        # کالا یک‌جا و فقط با ensure_product حل می‌شود تا مسیر تکراری نماند.
        line_total = money(gross - discount)
        subtotal += line_total
        items.append(
            {
                "position": index,
                "product": None,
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


def find_product(name: str) -> Product | None:
    """کالا را با نام یکسان پیدا می‌کند؛ کالای حذف‌شده هم برگردانده می‌شود تا رکورد تکراری ساخته نشود."""
    key = name_key(name or "")
    if not key:
        return None
    return Product.objects.filter(name_norm=key).order_by("is_deleted", "id").first()


def ensure_product(name: str, *, model: str = "", price=None) -> Product | None:
    """نام کالای تازهٔ فاکتور را یک‌بار در فهرست محصولات ذخیره می‌کند (بدون کالای تکراری)."""
    cleaned = normalize_text(name or "").strip()
    if not cleaned:
        return None
    existing = find_product(cleaned)
    if existing:
        return existing
    return Product.objects.create(
        name=cleaned[:180],
        model=normalize_text(model or "").strip()[:100],
        default_price=money(price or 0),
    )


def _sale_cheques(data: dict, sale_date: date) -> list[dict]:
    """ردیف‌های چک فرم فروش؛ هر چک سررسید و مبلغ مستقل خودش را دارد."""
    rows: list[dict] = []
    for index, raw in enumerate(data.get("cheques") or [], start=1):
        if not isinstance(raw, dict):
            raise LedgerError(f"ردیف چک {index} معتبر نیست.")
        amount = money(raw.get("amount") or 0)
        if amount <= 0:
            continue
        due = raw.get("due_date") or add_jalali_months(
            data.get("first_due_date") or add_jalali_months(sale_date, 1), index - 1
        )
        rows.append(
            {
                "number": ((raw.get("number") or "").strip() or str(index))[:60],
                "bank_name": (raw.get("bank_name") or "").strip()[:120],
                "amount": amount,
                "due_date": due,
            }
        )
    return rows


def _check_payment_plan(
    *, total: Decimal, down_payment: Decimal, cash_amount: Decimal, cheques: list[dict]
) -> None:
    """کنترل تطابق جمع‌ها: پیش‌پرداخت + نقدی + چک‌ها باید برابر مبلغ فاکتور باشد."""
    if down_payment < 0 or cash_amount < 0:
        raise LedgerError("پیش‌پرداخت و پرداخت نقدی نمی‌توانند منفی باشند.")
    if down_payment + cash_amount > total + CENT:
        raise LedgerError("جمع پیش‌پرداخت و پرداخت نقدی از مبلغ کل بیشتر است.")
    if not cheques:
        return
    if down_payment + cash_amount >= total:
        raise LedgerError(
            "در فروش چکی/اقساطی، پیش‌پرداخت و نقدی نباید کل مبلغ را پوشش دهند. "
            "یا مبلغ چک‌ها را کم کنید یا پرداخت را نقدی ثبت کنید."
        )
    expected = money(total - down_payment - cash_amount)
    got = money(sum((row["amount"] for row in cheques), Decimal("0.00")))
    if abs(got - expected) > CENT:
        raise LedgerError(
            f"جمع چک‌ها {got:,.0f} با مانده پرداختنی {expected:,.0f} برابر نیست؛ "
            f"اختلاف {money(got - expected):,.0f}."
        )


def _expected_plan(
    *, cheques: list[dict], count: int, first_due: date, remaining: Decimal
) -> list[dict]:
    if cheques:
        return [
            {"due_date": row["due_date"], "amount": row["amount"]} for row in cheques
        ]
    if count <= 0 or remaining <= 0:
        return []
    return [
        {"due_date": add_jalali_months(first_due, index), "amount": amount}
        for index, amount in enumerate(_installment_amounts(remaining, count))
    ]


def _current_plan(sale: Sale) -> list[dict]:
    return [
        {"due_date": item.due_date, "amount": money(item.amount)}
        for item in sale.installments.order_by("number")
    ]


def _update_cheque_metadata(sale: Sale, cheques: list[dict]) -> None:
    """در فروش دارای پرداخت، فقط شماره/بانک چک‌های واریزنشده به‌روز می‌شود؛

    مبلغ/سررسید و اقساط دست نمی‌خورند تا تخصیص پرداخت‌ها نیمه‌کاره نشود.
    """
    received = list(
        sale.cheques.filter(status=Cheque.Status.RECEIVED).order_by("due_date", "id")
    )
    if len(received) != len(cheques):
        raise LedgerError(
            "در فروش دارای پرداخت، تعداد چک‌ها را نمی‌توان تغییر داد؛ "
            "ابتدا پرداخت‌ها را برگشت دهید."
        )
    buckets: dict[tuple, list[Cheque]] = {}
    for cheque in received:
        buckets.setdefault((money(cheque.amount), cheque.due_date), []).append(cheque)
    for row in cheques:
        bucket = buckets.get((money(row["amount"]), row["due_date"]))
        if not bucket:
            raise LedgerError(
                "در فروش دارای پرداخت، مبلغ/سررسید چک‌ها را نمی‌توان تغییر داد؛ "
                "ابتدا پرداخت‌ها را برگشت دهید."
            )
        cheque = bucket.pop(0)
        changed = []
        if cheque.number != row["number"]:
            cheque.number = row["number"]
            changed.append("number")
        if cheque.bank_name != row["bank_name"]:
            cheque.bank_name = row["bank_name"]
            changed.append("bank_name")
        if changed:
            cheque.save(update_fields=changed + ["updated_at"])


def _auto_payment_total(sale: Sale, note: str) -> Decimal:
    value = sale.payments.filter(is_void=False, note=note).aggregate(
        total=Sum("amount")
    )["total"]
    return money(value or 0)


def _create_sale_cheques(sale: Sale, rows: list[dict]) -> list[Cheque]:
    """برای هر چک یک قسط با همان مبلغ و سررسید می‌سازد؛ واریز چک بعداً پرداخت واقعی می‌سازد."""
    created: list[Cheque] = []
    for index, row in enumerate(rows, start=1):
        cheque = Cheque.objects.create(
            customer=sale.customer,
            sale=sale,
            amount=row["amount"],
            number=row["number"],
            bank_name=row["bank_name"],
            due_date=row["due_date"],
            status=Cheque.Status.RECEIVED,
            note=f"چک فروش #{sale.pk}",
        )
        Installment.objects.create(
            sale=sale, number=index, due_date=cheque.due_date, amount=cheque.amount
        )
        created.append(cheque)
    return created


def create_sale(data: dict, *, actor: str = "کاربر محلی", source: str = AuditLog.Source.MANUAL) -> Sale:
    ensure_period_open(data.get("sale_datetime"))
    settings = AppSettings.load()
    customer = data["customer"]
    seller = data["seller"]
    items, _subtotal, invoice_discount, total = _build_sale_items(data)
    down_payment = money(data.get("down_payment") or 0)
    cash_amount = money(data.get("cash_amount") or 0)
    sale_date = data["sale_datetime"].date()
    cheques = _sale_cheques(data, sale_date)
    if total <= 0:
        raise LedgerError("مبلغ کل فروش باید بزرگ‌تر از صفر باشد.")
    _check_payment_plan(
        total=total, down_payment=down_payment, cash_amount=cash_amount, cheques=cheques
    )
    payment_type = data.get("payment_type") or Sale.PaymentType.CASH
    if cheques:
        payment_type = Sale.PaymentType.INSTALLMENT
    installment_count = int(data.get("installment_count") or 0)
    if (
        payment_type == Sale.PaymentType.INSTALLMENT
        and not cheques
        and installment_count
        and down_payment + cash_amount >= total
    ):
        raise LedgerError("برای فروش اقساطی، پیش‌پرداخت و نقدی نمی‌تواند کل مبلغ را پوشش دهد.")

    with transaction.atomic():
        for item in items:
            item["product"] = ensure_product(
                item["product_name"], model=item["model"], price=item["unit_price"]
            )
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
            commission_rate=commission_rate(settings, seller.is_self, data["sale_datetime"]),
            commission_reason=commission_rule_label(
                settings, seller.is_self, data["sale_datetime"]
            ),
            operating_mode=settings.operating_mode,
            commission_base_type=settings.commission_base,
            commission_base_amount=total,
            commission_amount=Decimal("0.00"),
            commission_reversed=Decimal("0.00"),
            sale_datetime=data["sale_datetime"],
            payment_type=payment_type,
            status=data.get("status") or Sale.Status.ACTIVE,
            down_payment=down_payment,
            notes=(data.get("notes") or "").strip(),
            attachment=data.get("attachment"),
            source_import_page=data.get("source_import_page"),
        )
        invoice_number = (data.get("invoice_number") or "").strip()
        if not invoice_number:
            jdate = to_jalali_date(sale.sale_datetime)
            invoice_number = (
                f"{jdate.year}-{sale.pk:05d}" if jdate else f"{sale.pk:05d}"
            )
        sale.invoice_number = invoice_number
        sale.save(update_fields=["invoice_number", "updated_at"])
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
                note=DOWN_PAYMENT_NOTE,
                source_import_page=data.get("source_import_page"),
            )
            allocate_payment(prepayment)

        if cash_amount > 0:
            cash_payment = Payment.objects.create(
                customer=customer,
                sale=sale,
                amount=cash_amount,
                paid_at=data["sale_datetime"],
                method=Payment.Method.CASH,
                note=CASH_PAYMENT_NOTE,
                source_import_page=data.get("source_import_page"),
            )
            allocate_payment(cash_payment)

        if cheques:
            _create_sale_cheques(sale, cheques)
        elif payment_type == Sale.PaymentType.INSTALLMENT and installment_count > 0:
            first_due = data.get("first_due_date") or add_jalali_months(sale_date, 1)
            build_installments(sale, installment_count, first_due)
        recalculate_commission(sale)
        audit("sale", sale.pk, "create", None, _json_sale(sale), source, actor)
    return sale


def update_sale(sale: Sale, data: dict, *, actor: str = "کاربر محلی") -> Sale:
    ensure_period_open(sale.sale_datetime)
    ensure_period_open(data.get("sale_datetime"))
    with transaction.atomic():
        old = _json_sale(sale)
        items, _subtotal, invoice_discount, total = _build_sale_items(data)
        for item in items:
            item["product"] = ensure_product(
                item["product_name"], model=item["model"], price=item["unit_price"]
            )
        if total <= 0:
            raise LedgerError("مبلغ کل فروش باید بزرگ‌تر از صفر باشد.")
        down_payment = money(data.get("down_payment") or 0)
        cash_amount = money(data.get("cash_amount") or 0)
        sale_date = data["sale_datetime"].date()
        cheques = _sale_cheques(data, sale_date)
        _check_payment_plan(
            total=total, down_payment=down_payment, cash_amount=cash_amount, cheques=cheques
        )
        payment_type = data.get("payment_type") or Sale.PaymentType.CASH
        if cheques:
            payment_type = Sale.PaymentType.INSTALLMENT
        installment_count = int(data.get("installment_count") or 0)
        has_payments = sale.payments.filter(is_void=False).exists()
        if has_payments:
            # پرداخت‌های واقعی حذف نمی‌شوند؛ فقط ویرایش‌هایی که با آن‌ها نمی‌خواند رد می‌شوند.
            if _auto_payment_total(sale, DOWN_PAYMENT_NOTE) != down_payment or (
                _auto_payment_total(sale, CASH_PAYMENT_NOTE) != cash_amount
            ):
                raise LedgerError(
                    "برای فروش دارای پرداخت، تغییر پیش‌پرداخت یا پرداخت نقدی مجاز نیست؛ "
                    "ابتدا پرداخت‌ها را برگشت دهید."
                )
            expected = _expected_plan(
                cheques=cheques,
                count=installment_count,
                first_due=data.get("first_due_date") or add_jalali_months(sale_date, 1),
                remaining=money(total - down_payment - cash_amount),
            )
            if expected != _current_plan(sale):
                raise LedgerError(
                    "برای فروش دارای پرداخت، تغییر جدول اقساط/چک مجاز نیست؛ "
                    "ابتدا پرداخت‌ها را برگشت دهید."
                )
            # شماره/بانک چک واریزنشده باید با فرم یکی بماند، نه اینکه بی‌صدا نادیده گرفته شود.
            _update_cheque_metadata(sale, cheques)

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
        # نرخ باید با فروشنده/تاریخ جدید از قانون خوانده شود؛ وگرنه نرخ قبلی روی
        # فروش فروشندهٔ دیگر باقی می‌ماند (خطای واقعی فروش همکار با ۳٪).
        rules = AppSettings.load()
        sale.commission_rate = commission_rate(rules, sale.seller_is_self, sale.sale_datetime)
        sale.commission_reason = commission_rule_label(
            rules, sale.seller_is_self, sale.sale_datetime
        )
        if (data.get("invoice_number") or "").strip():
            sale.invoice_number = data["invoice_number"].strip()
        sale.payment_type = payment_type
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

        if not has_payments:
            # برنامه قبلی (اقساط، چک‌های واریزنشده و پرداخت‌های خودکار) با برنامه جدید جایگزین می‌شود.
            sale.installments.all().delete()
            sale.cheques.all().delete()
            if down_payment > 0:
                prepayment = Payment.objects.create(
                    customer=sale.customer,
                    sale=sale,
                    amount=down_payment,
                    paid_at=sale.sale_datetime,
                    method=Payment.Method.CASH,
                    note=DOWN_PAYMENT_NOTE,
                )
                allocate_payment(prepayment)
            if cash_amount > 0:
                cash_payment = Payment.objects.create(
                    customer=sale.customer,
                    sale=sale,
                    amount=cash_amount,
                    paid_at=sale.sale_datetime,
                    method=Payment.Method.CASH,
                    note=CASH_PAYMENT_NOTE,
                )
                allocate_payment(cash_payment)
            if cheques:
                _create_sale_cheques(sale, cheques)
            elif payment_type == Sale.PaymentType.INSTALLMENT and installment_count > 0:
                build_installments(
                    sale,
                    installment_count,
                    data.get("first_due_date") or add_jalali_months(sale_date, 1),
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


def legacy_commission_rows(today: date | None = None) -> list[dict]:
    """پورسانت‌های قدیمی/برج (مثل پورسانت برج ۶ تا ۸) با ماندهٔ پرداخت‌نشده.

    ردیفی که تاریخ سررسیدش نرسیده هنوز در مانده حساب نمی‌شود؛ مثلاً پورسانت
    برج ۸ (آبان) از آخر آذر به مانده اضافه می‌شود.
    """
    today = today or timezone.localdate()
    rows = []
    for item in CommissionSettlement.objects.order_by("settled_at", "pk"):
        balance_date = item.balance_date
        scheduled = bool(item.counts_in_balance and balance_date and balance_date > today)
        counts = bool(item.counts_in_balance and not scheduled)
        rows.append(
            {
                "id": item.pk,
                "label": item.title or f"پورسانت برج {item.amount:,.0f}",
                "earned": money(item.amount),
                "paid": money(item.amount_paid),
                "amount": item.remaining_amount,
                "due_date": balance_date,
                "settled": item.is_settled,
                "counts": counts,
                "scheduled": scheduled,
                "status_label": item.status_label,
            }
        )
    return rows


def commission_payout_reminders(
    today: date | None = None, months_back: int = 12, include_settled: bool = False
) -> list[dict]:
    """پورسانت هر ماه با یک ماه تأخیر (پایان ماه بعد) قابل دریافت است و ماه جاری یادآوری نمی‌شود.

    امروز در آذر باشیم: یادآوری از آبان و قبل از آن است، نه آذر که هنوز تمام نشده.
    """
    today = today or timezone.localdate()
    today_j = to_jalali_date(today)
    assert today_j is not None
    reminders: list[dict] = []
    for offset in range(1, months_back + 1):
        total = today_j.year * 12 + (today_j.month - 1) - offset
        year, month = total // 12, total % 12 + 1
        start = first_day_of_jalali_month(year, month)
        next_total = total + 1
        end = first_day_of_jalali_month(next_total // 12, next_total % 12 + 1)
        sales = list(
            Sale.objects.filter(
                sale_datetime__date__gte=start, sale_datetime__date__lt=end
            ).exclude(status=Sale.Status.RETURNED)
        )
        earned = sum((sale.net_commission for sale in sales), Decimal("0.00"))
        paid = sum(
            (sale.commission_paid_amount for sale in sales), Decimal("0.00")
        )
        balance = money(earned - paid)
        if earned <= 0:
            continue
        # ماه تسویه‌شده فقط وقتی خواسته شود (جدول ماه‌به‌ماه «پورسانت من») می‌آید.
        if balance <= 0 and not include_settled:
            continue
        due = commission_payout_date(start)
        year_label = format_jalali(start).split("/")[0]
        reminders.append(
            {
                "year": year,
                "month": month,
                "label": f"{MONTHS[month - 1]} {year_label}",
                "earned": money(earned),
                "paid": money(paid),
                "amount": balance,
                "due_date": due,
                "ready": bool(due and due <= today),
                "settled": balance <= 0,
            }
        )
    if include_settled:
        return sorted(reminders, key=lambda item: (item["year"], item["month"]), reverse=True)
    return sorted(reminders, key=lambda item: (not item["ready"], item["due_date"]))


def commission_totals(today=None) -> dict:
    """سه مفهوم مستقل: پورسانت ایجادشده، سررسیدشده و پرداخت‌شده.

    دریافتی‌های قدیمی (پورسانت برج) در `CommissionSettlement` نگهداری می‌شوند اما
    سند پرداخت پورسانت فروش‌های فروشگاه نیستند و از طلب فروش‌ها کم نمی‌شوند؛
    فقط برای شفافیت به‌صورت `legacy_received` برگردانده می‌شوند.
    """
    today = today or timezone.localdate()
    sales = list(Sale.objects.all())
    earned = Decimal("0.00")
    returned = Decimal("0.00")
    due = Decimal("0.00")
    due_paid = Decimal("0.00")
    pending = Decimal("0.00")
    for sale in sales:
        net = sale.net_commission
        paid = sale.commission_paid_amount
        earned += net
        returned += sale.commission_reversed
        sale_due = sale.commission_due_date
        if sale_due and sale_due <= today and sale.status != Sale.Status.RETURNED:
            due += net
            due_paid += min(paid, net)
        else:
            pending += net
    paid_total = CommissionPayoutLine.objects.aggregate(total=Sum("amount"))["total"] or Decimal(
        "0.00"
    )
    # پورسانت‌های قدیمی/برج: آن‌هایی که کاربر کنار گذاشته فقط در گزارش می‌آیند،
    # آن‌هایی که سررسیدشان نرسیده در `legacy_scheduled` می‌آیند تا روز موعود،
    # و بقیه در ماندهٔ طلب حساب می‌شوند.
    legacy_total = legacy_received = legacy_scheduled = legacy_excluded = Decimal("0.00")
    scheduled_dates = []
    for item in CommissionSettlement.objects.all():
        unpaid = item.amount - item.amount_paid
        if not item.counts_in_balance:
            legacy_excluded += unpaid
        elif item.counts_from and item.counts_from > today:
            legacy_scheduled += unpaid
            scheduled_dates.append(item.counts_from)
        else:
            legacy_total += item.amount
            legacy_received += item.amount_paid
    legacy_outstanding = money(legacy_total - legacy_received)
    legacy_scheduled = money(legacy_scheduled)
    legacy_excluded = money(legacy_excluded)
    legacy_scheduled_date = min(scheduled_dates, default=None)
    return {
        "earned": money(earned + returned),
        "reversed": money(returned),
        "net": money(earned),
        "due": money(due),
        "pending": money(pending),
        "paid": money(paid_total),
        "due_unpaid": money(due - due_paid),
        "unpaid": money(earned - Decimal(str(paid_total))),
        "legacy_received": money(legacy_received),
        "legacy_total": money(legacy_total),
        "legacy_outstanding": legacy_outstanding,
        "legacy_scheduled": legacy_scheduled,
        "legacy_scheduled_date": legacy_scheduled_date,
        "legacy_excluded": legacy_excluded,
        "payable": money(earned - Decimal(str(paid_total))),
        # سازگاری با صفحات قبلی که «settled» را نشان می‌دهند.
        "settled": money(paid_total),
    }


def record_commission_payout(
    *,
    amount,
    paid_at=None,
    reference: str = "",
    note: str = "",
    allocations: dict[int, Decimal] | None = None,
    actor: str = "کاربر محلی",
) -> CommissionPayout:
    """ثبت سند دریافت پورسانت و تخصیصش به فروش‌ها (پیش‌فرض: قدیمی‌ترین سررسید اول).

    بدون این سند، هیچ مبلغی از طلب پورسانت کم نمی‌شود و بیش از ماندهٔ هر فروش
    تخصیص نمی‌یابد.
    """
    amount = money(amount)
    if amount <= 0:
        raise LedgerError("مبلغ دریافت پورسانت باید بزرگ‌تر از صفر باشد.")
    with transaction.atomic():
        payout = CommissionPayout.objects.create(
            amount=amount,
            paid_at=paid_at or timezone.localdate(),
            reference=(reference or "").strip(),
            note=(note or "").strip(),
        )
        if allocations:
            total_manual = sum((money(value) for value in allocations.values()), Decimal("0.00"))
            if total_manual > amount + CENT:
                raise LedgerError("جمع تخصیص از مبلغ دریافت بیشتر است.")
            for sale_id, value in allocations.items():
                value = money(value)
                if value <= 0:
                    continue
                sale = Sale.objects.select_for_update().filter(pk=sale_id).first()
                if not sale:
                    raise LedgerError("فروش انتخاب‌شده پیدا نشد.")
                if value > sale.commission_remaining_amount + CENT:
                    raise LedgerError(
                        f"مبلغ تخصیص برای فروش #{sale.pk} از مانده پورسانت آن بیشتر است."
                    )
                CommissionPayoutLine.objects.create(payout=payout, sale=sale, amount=value)
        else:
            remaining = amount
            open_sales = (
                Sale.objects.select_for_update()
                .exclude(status=Sale.Status.RETURNED)
                .order_by("sale_datetime", "pk")
            )
            for sale in open_sales:
                if remaining <= 0:
                    break
                space = sale.commission_remaining_amount
                if space <= 0:
                    continue
                value = min(space, remaining)
                CommissionPayoutLine.objects.create(payout=payout, sale=sale, amount=money(value))
                remaining -= value
            if remaining > CENT:
                raise LedgerError(
                    "مبلغ دریافت از مجموع پورسانت پرداخت‌نشده بیشتر است؛ "
                    f"حداکثر {amount - remaining:,.0f} قابل تخصیص است."
                )
        audit(
            "commission_payout",
            payout.pk,
            "create",
            None,
            {
                "amount": str(payout.amount),
                "paid_at": str(payout.paid_at),
                "allocated": str(payout.allocated_amount),
            },
            actor=actor,
        )
    return payout


def record_month_commission_payout(
    *,
    year: int,
    month: int,
    amount: Decimal | None = None,
    full: bool = False,
    paid_at=None,
    reference: str = "",
    note: str = "",
    actor: str = "کاربر محلی",
) -> CommissionPayout:
    """ثبت دریافت پورسانت یک ماه شمسی مشخص.

    تیک «پرداخت شد» یعنی کل ماندهٔ همان ماه، و مبلغ دستی فقط همان مقدار را از
    قدیمی‌ترین فروش همان ماه کسر می‌کند؛ بقیهٔ ماه‌ها دست نمی‌خورند.
    """
    year = int(year)
    month = int(month)
    if not 1 <= month <= 12:
        raise LedgerError("ماه انتخاب‌شده معتبر نیست.")
    start = first_day_of_jalali_month(year, month)
    total = year * 12 + (month - 1) + 1
    end = first_day_of_jalali_month(total // 12, total % 12 + 1)
    label = f"{MONTHS[month - 1]} {year}"
    with transaction.atomic():
        sales = (
            Sale.objects.select_for_update()
            .filter(sale_datetime__date__gte=start, sale_datetime__date__lt=end)
            .exclude(status=Sale.Status.RETURNED)
            .order_by("sale_datetime", "pk")
        )
        open_sales = []
        for sale in sales:
            space = sale.commission_remaining_amount
            if space > 0:
                open_sales.append((sale, space))
        balance = money(sum((space for _, space in open_sales), Decimal("0.00")))
        if not open_sales:
            raise LedgerError(f"برای {label} پورسانت پرداخت‌نشده‌ای نمانده است.")
        if full:
            value = balance
        else:
            value = money(amount)
            if value <= 0:
                raise LedgerError("مبلغ پرداخت‌شده باید بزرگ‌تر از صفر باشد.")
            if value > balance:
                raise LedgerError(
                    f"مبلغ واردشده از ماندهٔ {label} ({balance:,.0f}) بیشتر است."
                )
        allocations: dict[int, Decimal] = {}
        left = value
        for sale, space in open_sales:
            if left <= 0:
                break
            part = money(min(space, left))
            allocations[sale.pk] = part
            left -= part
        return record_commission_payout(
            amount=value,
            paid_at=paid_at,
            reference=reference,
            note=note or f"پورسانت {label}",
            allocations=allocations,
            actor=actor,
        )


def recalc_all_commissions(*, dry_run: bool = False) -> dict:
    """نرخ و مبلغ پورسانت همهٔ فروش‌ها را با قاعدهٔ فعلی بازمحاسبه می‌کند.

    نرخ هر فروش موقع ثبت روی خودش ذخیره می‌شود؛ بعد از تغییر قاعده باید یک‌بار
    اجرا شود تا فروش‌های قبلی هم با نرخ درست حساب شوند.
    """
    settings_obj = AppSettings.load()
    before_total = Decimal("0.00")
    after_total = Decimal("0.00")
    changed: list[dict] = []
    with transaction.atomic():
        for sale in Sale.objects.order_by("sale_datetime", "pk"):
            old_rate = sale.commission_rate
            old_net = money(sale.commission_amount - sale.commission_reversed)
            before_total += old_net
            sale.commission_rate = commission_rate(
                settings_obj, sale.seller_is_self, sale.sale_datetime
            )
            sale.commission_reason = commission_rule_label(
                settings_obj, sale.seller_is_self, sale.sale_datetime
            )
            sale.save(update_fields=["commission_rate", "commission_reason", "updated_at"])
            recalculate_commission(sale)
            sale.refresh_from_db()
            after_total += sale.net_commission
            if old_rate != sale.commission_rate or old_net != sale.net_commission:
                audit(
                    "sale",
                    sale.pk,
                    "recalc_commission",
                    {"rate": str(old_rate), "net": str(old_net)},
                    {"rate": str(sale.commission_rate), "net": str(sale.net_commission)},
                    source=AuditLog.Source.SYSTEM,
                    actor="بازمحاسبهٔ سیستم",
                )
                changed.append(
                    {"sale": sale, "old_rate": old_rate, "old_net": old_net}
                )
        if dry_run:
            transaction.set_rollback(True)
    return {
        "changed": len(changed),
        "before": money(before_total),
        "after": money(after_total),
        "rows": changed,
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
