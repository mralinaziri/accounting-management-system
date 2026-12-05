from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from . import ai
from .defaults import DEFAULT_OWNER_SELLER
from .jalali import parse_jalali_date, parse_time
from .models import (
    AppSettings,
    AuditLog,
    Customer,
    ImportPage,
    ImportRow,
    Payment,
    Product,
    Sale,
    Seller,
)
from .services import (
    LedgerError,
    audit,
    convert_currency,
    create_payment,
    create_sale,
    money,
    parse_amount_text,
    sale_duplicate_warning,
    money as money_fn,
)


def _as_text(value) -> str:
    return str(value or "").strip()


def _resolve_date(row: dict) -> date | None:
    value = row.get("parsed_date")
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, str) and value.strip():
        parsed = parse_jalali_date(value)
        if parsed:
            return parsed
    return parse_jalali_date(_as_text(row.get("date_text")))


def _normalize_items(raw_items, settings: AppSettings, issues: list[str]) -> list[dict]:
    """ردیف‌های چندقلمی استخراج‌شده از عکس را برای پیش‌نمایش و ثبت آماده می‌کند."""
    if not isinstance(raw_items, list):
        return []
    items: list[dict] = []
    for index, raw in enumerate(raw_items, start=1):
        if not isinstance(raw, dict):
            continue
        name = _as_text(raw.get("product_name") or raw.get("name"))
        if not name:
            issues.append(f"نام کالای ردیف {index} خوانده نشد.")
            continue
        unit_text = _as_text(raw.get("unit_price_text") or raw.get("price_text"))
        unit_value = raw.get("unit_price") or raw.get("price")
        if unit_text:
            parsed, parsed_currency, reason = parse_amount_text(unit_text)
            if parsed is None and unit_value not in (None, ""):
                parsed = money_fn(unit_value)
            if reason:
                issues.append(f"ردیف {index}: {reason}")
        else:
            parsed, parsed_currency = (
                (money_fn(unit_value), None) if unit_value not in (None, "") else (None, None)
            )
        unit_price = convert_currency(parsed, parsed_currency or settings.currency, settings.currency)
        try:
            quantity = Decimal(_as_text(raw.get("quantity") or "1").replace(",", ""))
        except Exception:
            quantity = Decimal("1")
            issues.append(f"تعداد ردیف {index} معتبر نبود و ۱ فرض شد.")
        discount_text = _as_text(raw.get("discount_text"))
        discount_value = raw.get("discount_amount") or raw.get("discount") or 0
        if discount_text:
            discount, discount_currency, _reason = parse_amount_text(discount_text)
            discount = convert_currency(
                discount, discount_currency or settings.currency, settings.currency
            )
        else:
            discount = money_fn(discount_value)
        gross = money_fn((unit_price or 0) * max(quantity, Decimal("0")))
        discount = min(max(discount or Decimal("0"), Decimal("0")), gross)
        items.append(
            {
                "product_name": name,
                "model": _as_text(raw.get("model")),
                "quantity": str(quantity),
                "unit_price": str(money_fn(unit_price or 0)),
                "discount_amount": str(discount),
                "line_total": str(money_fn(gross - discount)),
                "notes": _as_text(raw.get("notes")),
            }
        )
    return items


def normalize_row(raw: dict, settings: AppSettings) -> dict:
    issues: list[str] = []
    if isinstance(raw.get("issues"), list):
        issues.extend(str(item) for item in raw["issues"] if item)
    if raw.get("needs_review") or raw.get("uncertain"):
        issues.append("هوش مصنوعی این ردیف را مشکوک علامت زده است.")
    kind = _as_text(raw.get("kind")).lower()
    if kind not in (ImportRow.Kind.SALE, ImportRow.Kind.PAYMENT):
        kind = ImportRow.Kind.SALE
        if raw.get("kind"):
            issues.append("نوع ردیف مشخص نبود؛ فروش فرض شد.")
    customer_name = _as_text(raw.get("customer_name") or raw.get("person_name"))
    if not customer_name:
        issues.append("نام مشتری خالی است.")
    amount = raw.get("amount")
    amount_text = _as_text(raw.get("amount_text"))
    currency = _as_text(raw.get("currency")).lower()
    if currency not in (AppSettings.Currency.TOMAN, AppSettings.Currency.RIAL):
        currency = settings.currency
    if amount in (None, ""):
        parsed_amount, parsed_currency, reason = parse_amount_text(amount_text)
        amount = parsed_amount
        if parsed_currency:
            currency = parsed_currency
        if reason:
            issues.append(reason)
    else:
        try:
            amount = money_fn(amount)
        except Exception:
            amount = None
            issues.append("مبلغ عددی معتبر نبود.")
    amount = convert_currency(amount, currency, settings.currency)
    items = _normalize_items(raw.get("items"), settings, issues)
    if items:
        item_total = sum((money_fn(item["line_total"]) for item in items), Decimal("0.00"))
        if amount is None or amount <= 0:
            amount = item_total
        elif abs(money_fn(amount) - item_total) > Decimal("1000"):
            issues.append("جمع ردیف‌ها با مبلغ کل خوانده‌شده اختلاف دارد؛ بررسی کنید.")
    if amount is None or amount <= 0:
        issues.append("مبلغ نیازمند بررسی است.")
    parsed_date = _resolve_date(raw)
    if not parsed_date:
        issues.append("تاریخ شمسی قابل خواندن نبود و نیازمند بررسی است.")
    percent = raw.get("percent")
    if percent in ("", None):
        percent = None
    else:
        try:
            percent = money_fn(percent)
        except Exception:
            percent = None
            issues.append("درصد نوشته‌شده معتبر نبود.")
    confidence = raw.get("confidence")
    try:
        confidence = Decimal(str(confidence)) if confidence not in (None, "") else None
        if confidence is not None and confidence > 1:
            confidence = min(Decimal("1"), confidence / Decimal("100"))
    except Exception:
        confidence = None
        issues.append("میزان اطمینان هوش مصنوعی معتبر نبود.")
    if confidence is not None and confidence < Decimal("0.7"):
        issues.append("اطمینان هوش مصنوعی پایین است.")
    customer = None
    if customer_name:
        customer = Customer.objects.filter(name__iexact=customer_name, is_deleted=False).first()
    duplicate_reason = sale_duplicate_warning(
        customer_id=customer.pk if customer else None,
        customer_name=customer_name,
        amount=amount,
        parsed_date=parsed_date,
        kind=kind,
    )
    return {
        "kind": kind,
        "person_name": _as_text(raw.get("person_name") or raw.get("seller_name")),
        "customer_name": customer_name,
        "customer": customer,
        "product_name": _as_text(raw.get("product_name")),
        "model": _as_text(raw.get("model")),
        "items": items,
        "amount": amount,
        "amount_text": amount_text,
        "currency": currency,
        "percent": percent,
        "date_text": _as_text(raw.get("date_text")),
        "parsed_date": parsed_date,
        "time_text": _as_text(raw.get("time_text")),
        "pos_name": _as_text(raw.get("pos_name") or raw.get("bank_name")),
        "payment_type": raw.get("payment_type")
        if raw.get("payment_type") in Sale.PaymentType.values
        else Sale.PaymentType.CASH,
        "installment_count": max(0, int(raw.get("installment_count") or 0)),
        "first_due_date": _resolve_date({"parsed_date": raw.get("first_due_date")}),
        "confidence": confidence,
        "issues": list(dict.fromkeys(issues)),
        "raw": raw,
        "duplicate_reason": duplicate_reason,
    }


def process_page(page: ImportPage, profile) -> ImportPage:
    if not profile:
        page.status = ImportPage.Status.ERROR
        page.error = "پروفایل هوش مصنوعی فعالی وجود ندارد. ابتدا تنظیمات AI را کامل کنید."
        page.save(update_fields=["status", "error", "updated_at"])
        return page
    page.status = ImportPage.Status.PROCESSING
    page.error = ""
    page.save(update_fields=["status", "error", "updated_at"])
    try:
        result = ai.extract_ledger(profile, page.image)
        settings = AppSettings.load()
        page.rows.all().delete()
        for raw in result["rows"]:
            if not isinstance(raw, dict):
                continue
            data = normalize_row(raw, settings)
            ImportRow.objects.create(page=page, **data)
        page.raw_response = str(result.get("raw", ""))[:200000]
        page.status = ImportPage.Status.REVIEWED
        page.processed_at = timezone.now()
        page.save()
        audit("import_page", page.pk, "processed", source=AuditLog.Source.AI_IMPORT)
    except Exception as exc:
        page.status = ImportPage.Status.ERROR
        page.error = str(exc)
        page.save(update_fields=["status", "error", "updated_at"])
    return page


def receipt_prefill(profile, image) -> dict:
    data = ai.extract_receipt(profile, image)
    settings = AppSettings.load()
    amount, currency, reason = parse_amount_text(data.get("amount_text"))
    if data.get("amount") not in (None, ""):
        try:
            amount = money(data["amount"])
            currency = data.get("currency") or currency
            reason = ""
        except Exception:
            pass
    if data.get("currency"):
        currency = data["currency"]
    parsed_date = _resolve_date(data)
    return {
        "amount": str(convert_currency(amount, currency, settings.currency) or ""),
        "date_text": data.get("date_text", ""),
        "parsed_date": parsed_date.isoformat() if parsed_date else "",
        "time_text": data.get("time_text", ""),
        "pos_name": data.get("pos_name") or data.get("bank_name") or "",
        "reference": data.get("reference", ""),
        "warning": reason,
        "raw": data,
    }


def _seller_for(row: ImportRow) -> Seller:
    name = row.person_name.strip()
    if name:
        found = Seller.objects.filter(name__iexact=name, active=True).first()
        if found:
            return found
    return Seller.objects.filter(is_self=True, active=True).first() or Seller.objects.create(
        name=DEFAULT_OWNER_SELLER, is_self=True
    )


def _customer_for(row: ImportRow) -> Customer:
    if row.customer:
        return row.customer
    name = row.customer_name.strip() or "مشتری ناشناس"
    customer = Customer.objects.filter(name__iexact=name, is_deleted=False).first()
    if customer:
        row.customer = customer
        row.save(update_fields=["customer", "updated_at"])
        return customer
    customer = Customer.objects.create(name=name, note="ساخته‌شده هنگام تأیید ورود از عکس")
    row.customer = customer
    row.save(update_fields=["customer", "updated_at"])
    return customer


def commit_row(row: ImportRow, *, actor: str = "کاربر محلی") -> ImportRow:
    if row.status not in (ImportRow.Status.APPROVED,):
        raise LedgerError("فقط ردیف تأییدشده قابل ثبت است.")
    if row.amount is None or row.amount <= 0:
        raise LedgerError("مبلغ معتبر نیست؛ ابتدا آن را در صفحه بازبینی اصلاح کنید.")
    if not row.parsed_date:
        raise LedgerError("تاریخ معتبر نیست؛ ابتدا آن را در صفحه بازبینی اصلاح کنید.")
    customer = _customer_for(row)
    paid_at = timezone.make_aware(
        datetime.combine(row.parsed_date, parse_time(row.time_text))
    )
    settings = AppSettings.load()
    amount = convert_currency(money(row.amount), row.currency or settings.currency, settings.currency)
    duplicate = sale_duplicate_warning(
        customer_id=customer.pk,
        customer_name=customer.name,
        amount=amount,
        parsed_date=row.parsed_date,
        kind=row.kind,
    )
    if duplicate and not row.duplicate_confirmed:
        raise LedgerError(
            f"{duplicate} اگر مطمئن هستید، گزینه «تأیید با وجود تکرار» را برای این ردیف بزنید."
        )
    with transaction.atomic():
        if row.kind == ImportRow.Kind.SALE:
            if not row.product_name.strip() and not row.items:
                raise LedgerError("نام کالا برای ثبت فروش لازم است.")
            discount = row.percent if row.percent is not None else Decimal("0.00")
            sale_items = row.items or []
            first_item = sale_items[0] if sale_items else {}
            sale = create_sale(
                {
                    "customer": customer,
                    "seller": _seller_for(row),
                    "product": Product.objects.filter(
                        name__iexact=row.product_name or first_item.get("product_name", "")
                    ).first(),
                    "product_name": row.product_name or first_item.get("product_name", ""),
                    "model": row.model or first_item.get("model", ""),
                    "items": sale_items,
                    "total_amount": amount,
                    "store_profit_percent": discount,
                    "sale_datetime": paid_at,
                    "payment_type": row.payment_type,
                    "status": Sale.Status.ACTIVE,
                    "down_payment": Decimal("0.00"),
                    "notes": "ثبت‌شده از عکس دفتر پس از تأیید کاربر",
                    "source_import_page": row.page,
                    "installment_count": row.installment_count,
                    "first_due_date": row.first_due_date,
                },
                actor=actor,
                source=AuditLog.Source.AI_IMPORT,
            )
            row.committed_sale = sale
            if row.installment_count:
                row.duplicate_confirmed = True
            row.status = ImportRow.Status.COMMITTED
            row.save(update_fields=["committed_sale", "status", "duplicate_confirmed", "updated_at"])
        else:
            prefill_sale = None
            payment = create_payment(
                {
                    "customer": customer,
                    "sale": prefill_sale,
                    "amount": amount,
                    "paid_at": paid_at,
                    "method": Payment.Method.POS if row.pos_name else Payment.Method.CASH,
                    "pos_name": row.pos_name,
                    "reference": "",
                    "note": "ثبت‌شده از عکس دفتر پس از تأیید کاربر",
                    "source_import_page": row.page,
                },
                actor=actor,
                source=AuditLog.Source.AI_IMPORT,
                confirm_duplicate=row.duplicate_confirmed,
                confirm_overpay=True,
            )
            row.committed_payment = payment
            row.status = ImportRow.Status.COMMITTED
            row.save(update_fields=["committed_payment", "status", "updated_at"])
        audit(
            "import_row",
            row.pk,
            "commit",
            before={"status": ImportRow.Status.APPROVED},
            after={"status": row.status, "source_page": row.page_id},
            source=AuditLog.Source.AI_IMPORT,
            actor=actor,
        )
    return row


def commit_approved(page: ImportPage, rows, *, actor: str = "کاربر محلی") -> tuple[int, list[str]]:
    committed = 0
    errors: list[str] = []
    for row in rows:
        if row.page_id != page.pk or row.status != ImportRow.Status.APPROVED:
            continue
        try:
            commit_row(row, actor=actor)
            committed += 1
        except Exception as exc:
            errors.append(f"ردیف {row.pk}: {exc}")
    if page.rows.exclude(status__in=[ImportRow.Status.PENDING, ImportRow.Status.APPROVED]).exists():
        page.status = ImportPage.Status.REVIEWED
        page.save(update_fields=["status", "updated_at"])
    return committed, errors
