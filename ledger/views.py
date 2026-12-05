from __future__ import annotations

import csv
import io
import time
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from django.conf import settings as django_settings
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import ai
from . import messengers
from . import rubika
from . import selfheal as heal
from .backup import (
    apply_pending_restore,
    backup_status,
    build_backup,
    clear_pending_restore,
    create_backup,
    list_backups,
    save_pending_restore,
)
from .defaults import DEFAULT_OWNER_SELLER
from .demo import create_demo_data, purge_demo_data
from .forms import (
    AiProfileForm,
    AppSettings,
    BackupRestoreForm,
    BroadcastForm,
    ChequeForm,
    CommissionPayoutForm,
    MonthCommissionPayoutForm,
    CustomerForm,
    DayCloseForm,
    ImportRowForm,
    MergeCustomersForm,
    MoneyMovementForm,
    MyInstallmentForm,
    PeriodUnlockForm,
    PaymentForm,
    PosForm,
    ProductForm,
    QuickEntryForm,
    ReminderForm,
    SaleForm,
    SellerForm,
    SettingsForm,
)
from .import_service import commit_approved, process_page, receipt_prefill
from .jalali import (
    MONTHS,
    add_jalali_months,
    format_jalali,
    format_time,
    jalali_month_range,
    parse_jalali_date,
    parse_time,
    to_jalali_date,
)
from .textnorm import name_key, normalize_text, similar_names
from .warnings import payment_warnings, sale_warnings
from .models import (
    AiProfile,
    AuditLog,
    Cheque,
    CommissionPayout,
    CommissionSettlement,
    Customer,
    DayClose,
    ImportPage,
    ImportRow,
    Installment,
    MoneyAccount,
    MoneyMovement,
    MyInstallment,
    Payment,
    PeriodLock,
    TrashEntry,
    PosDevice,
    Product,
    Sale,
    SaleItem,
    Seller,
)
from .services import (
    DuplicatePaymentError,
    LedgerError,
    recalc_all_commissions,
    anomalies,
    audit,
    bounce_cheque,
    change_sale_status,
    cheque_totals,
    commission_payout_reminders,
    commission_rate,
    commission_totals,
    legacy_commission_rows,
    create_cheque,
    create_my_installments,
    create_payment,
    create_sale,
    customer_totals,
    day_close_lines,
    delete_trust_movement,
    deposit_cheque,
    installment_status,
    link_payment,
    merge_customers,
    money,
    move_to_trash,
    my_installment_totals,
    purge_expired_trash,
    record_commission_payout,
    record_month_commission_payout,
    record_trust_movement,
    restore_from_trash,
    save_day_close,
    parse_amount_text,
    pay_my_installment,
    reset_my_installment,
    sale_duplicate_warning,
    self_friday_rate,
    trust_movement_summary,
    undo_cheque_deposit,
    update_payment,
    update_sale,
    void_payment,
)


def _paginate(request, queryset, per_page: int = 30):
    return Paginator(queryset, per_page).get_page(request.GET.get("page"))


def _date_range(request):
    start = parse_jalali_date(request.GET.get("from")) if request.GET.get("from") else None
    end = parse_jalali_date(request.GET.get("to")) if request.GET.get("to") else None
    if start and end and start > end:
        start, end = end, start
    return start, end


def _date_label(start, end) -> str:
    if start and end:
        return f"{format_jalali(start)} تا {format_jalali(end)}"
    if start:
        return f"از {format_jalali(start)}"
    if end:
        return f"تا {format_jalali(end)}"
    return "همه تاریخ‌ها"


def _product_names() -> list[str]:
    """نام کالاها برای پیشنهاد در فرم فروش، بدون تکرار و مرتب‌شده."""
    names = set(Product.objects.filter(is_deleted=False).values_list("name", flat=True))
    names.update(
        SaleItem.objects.order_by("-created_at").values_list("product_name", flat=True)[:300]
    )
    return sorted(names)


def _filter_sales(request):
    qs = Sale.objects.select_related("customer", "seller", "product").prefetch_related(
        "installments", "items"
    )
    start, end = _date_range(request)
    if start:
        qs = qs.filter(sale_datetime__date__gte=start)
    if end:
        qs = qs.filter(sale_datetime__date__lte=end)
    seller = request.GET.get("seller")
    if seller:
        qs = qs.filter(seller_id=seller)
    customer = request.GET.get("customer")
    if customer:
        qs = qs.filter(customer_id=customer)
    status = request.GET.get("status")
    if status:
        qs = qs.filter(status=status)
    sale_type = request.GET.get("sale_type")
    if sale_type == "self":
        qs = qs.filter(seller_is_self=True)
    elif sale_type == "other":
        qs = qs.filter(seller_is_self=False)
    pos = request.GET.get("pos")
    if pos:
        # زیرپرس‌وجو تا جمع مبالغ با تکرار ردیف‌های پرداخت چند برابر نشود.
        qs = qs.filter(
            pk__in=Payment.objects.filter(is_void=False, pos_id=pos).values("sale_id")
        )
    query = (request.GET.get("q") or "").strip()
    if query:
        key = name_key(query)
        qs = qs.filter(
            Q(customer__name_norm__icontains=key)
            | Q(product_name__icontains=normalize_text(query))
            | Q(model__icontains=normalize_text(query))
            | Q(customer__phone__icontains=normalize_text(query))
            | Q(
                pk__in=SaleItem.objects.filter(
                    Q(product_name__icontains=normalize_text(query))
                    | Q(model__icontains=normalize_text(query))
                ).values("sale_id")
            )
        )
    return qs


def _filter_payments(request):
    qs = Payment.objects.select_related("customer", "sale", "pos").filter(is_void=False)
    start, end = _date_range(request)
    if start:
        qs = qs.filter(paid_at__date__gte=start)
    if end:
        qs = qs.filter(paid_at__date__lte=end)
    customer = request.GET.get("customer")
    if customer:
        qs = qs.filter(customer_id=customer)
    pos = request.GET.get("pos")
    if pos:
        qs = qs.filter(pos_id=pos)
    seller = request.GET.get("seller")
    if seller:
        qs = qs.filter(sale__seller_id=seller)
    if request.GET.get("unlinked") == "1":
        qs = qs.filter(sale__isnull=True)
    return qs


def _sum(qs, field):
    return qs.aggregate(total=Sum(field))["total"] or Decimal("0.00")


def _deliver_file(request, payload: bytes, filename: str, content_type: str):
    """در نسخه وب دانلود معمولی؛ در نسخه دسکتاپ ذخیره مستقیم در پوشه Downloads."""
    if getattr(django_settings, "DESKTOP_MODE", False):
        downloads = Path.home() / "Downloads"
        downloads.mkdir(parents=True, exist_ok=True)
        target = downloads / filename
        stem, suffix = target.stem, target.suffix
        counter = 1
        while target.exists():
            target = downloads / f"{stem} ({counter}){suffix}"
            counter += 1
        target.write_bytes(payload)
        return render(
            request,
            "ledger/file_saved.html",
            {"path": str(target), "filename": target.name},
        )
    response = HttpResponse(payload, content_type=content_type)
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def _export_rows(request, filename: str, headers: list[str], rows: list[list]):
    buffer = io.StringIO()
    buffer.write("\ufeff")
    writer = csv.writer(buffer)
    writer.writerow(headers)
    writer.writerows(rows)
    return _deliver_file(
        request, buffer.getvalue().encode("utf-8"), filename, "text/csv; charset=utf-8"
    )


def dashboard(request):
    today = timezone.localdate()
    settings_obj = AppSettings.load()
    seller_mode = settings_obj.is_seller_mode
    month_start, month_end = jalali_month_range(today)
    today_sales = Sale.objects.filter(sale_datetime__date=today).exclude(status=Sale.Status.RETURNED)
    month_sales = Sale.objects.filter(
        sale_datetime__date__gte=month_start, sale_datetime__date__lt=month_end
    ).exclude(status=Sale.Status.RETURNED)
    today_payments = Payment.objects.filter(paid_at__date=today, is_void=False)
    pos_today = (
        today_payments.values("pos_name")
        .annotate(total=Sum("amount"), count=Count("id"))
        .order_by("-total")
    )
    overdue = [
        item
        for item in Installment.objects.select_related("sale__customer")
        .exclude(sale__status=Sale.Status.RETURNED)
        .prefetch_related("allocations")
        if item.is_overdue
    ]
    totals = commission_totals()
    payout_reminders = commission_payout_reminders(today)
    seller_rows = list(
        month_sales.values("seller__name", "seller__is_self")
        .annotate(
            total=Sum("total_amount"),
            count=Count("id"),
            commission=Sum("commission_amount"),
        )
        .order_by("-total")
    )
    my_rows = [row for row in seller_rows if row["seller__is_self"]]
    other_rows = [row for row in seller_rows if not row["seller__is_self"]]
    unpaid_sales = Sale.objects.exclude(status=Sale.Status.RETURNED)
    customer_debt = _sum(unpaid_sales, "total_amount") - _sum(
        Payment.objects.filter(is_void=False), "amount"
    )
    # کل حساب کتاب با همکار: پورسانت سررسیدهٔ پرداخت‌نشده + طلب ثبت‌شدهٔ من از او.
    trust_account_obj = MoneyAccount.load()
    trust = trust_movement_summary(trust_account_obj)
    account_due = money(
        totals["due_unpaid"] + trust["owed"] + totals["legacy_outstanding"]
    )
    context = {
        "today": today,
        "operating_mode": settings_obj.operating_mode,
        "operating_mode_label": settings_obj.operating_mode_label,
        "is_seller_mode": seller_mode,
        "seller_rows": seller_rows,
        "my_month_total": sum((row["total"] or Decimal("0.00") for row in my_rows), Decimal("0.00")),
        "my_month_count": sum(row["count"] for row in my_rows),
        "other_month_total": sum((row["total"] or Decimal("0.00") for row in other_rows), Decimal("0.00")),
        "other_month_count": sum(row["count"] for row in other_rows),
        "my_month_commission": sum(
            (row["commission"] or Decimal("0.00") for row in my_rows), Decimal("0.00")
        ),
        "other_month_commission": sum(
            (row["commission"] or Decimal("0.00") for row in other_rows), Decimal("0.00")
        ),
        "paid_today_total": _sum(today_payments, "amount"),
        "customer_debt_total": money(customer_debt),
        "trust_account": trust_account_obj,
        "trust_summary": trust,
        "account_owed_total": account_due,
        "account_due_commission": totals["due_unpaid"],
        "account_legacy_outstanding": totals["legacy_outstanding"],
        "today_label": format_jalali(today, "long"),
        "month_label": format_jalali(month_start, "long"),
        "today_sales_total": _sum(today_sales, "total_amount"),
        "today_sales_count": today_sales.count(),
        "month_sales_total": _sum(month_sales, "total_amount"),
        "month_sales_count": month_sales.count(),
        "commission": totals,
        "commission_reminders": payout_reminders,
        "commission_reminder": next((item for item in payout_reminders if item["ready"]), payout_reminders[0] if payout_reminders else None),
        "backup_status": backup_status(),
        "pos_today": pos_today,
        "overdue": overdue[:8],
        "overdue_count": len(overdue),
        "anomalies": anomalies(),
        "recent_sales": Sale.objects.select_related("customer", "seller").order_by("-sale_datetime")[:6],
        "recent_payments": Payment.objects.select_related("customer", "pos").filter(is_void=False).order_by("-paid_at")[:6],
        "cheque_stats": cheque_totals(),
        "cheque_due": [
            item
            for item in Cheque.objects.select_related("customer")
            .filter(status=Cheque.Status.RECEIVED)
            .order_by("due_date")
            if item.is_due
        ][:6],
        "my_installments": my_installment_totals(),
        "my_open": list(
            MyInstallment.objects.filter(status=MyInstallment.Status.OPEN).order_by("due_date")[:6]
        ),
    }
    return render(request, "ledger/dashboard.html", context)


def sale_list(request):
    qs = _filter_sales(request)
    page_obj = _paginate(request, qs)
    context = {
        "page_obj": page_obj,
        "sales": page_obj.object_list,
        "range_label": _date_label(*_date_range(request)),
        "filtered_total": _sum(qs, "total_amount"),
        "sellers": Seller.objects.filter(active=True),
        "customers": Customer.objects.filter(is_deleted=False),
        "statuses": Sale.Status.choices,
        "query": request.GET.get("q", ""),
    }
    return render(request, "ledger/sale_list.html", context)


@require_http_methods(["GET", "POST"])
def sale_create(request):
    initial = {"sale_date": format_jalali(timezone.localdate()), "sale_time": timezone.localtime().strftime("%H:%M")}
    if request.GET.get("customer"):
        initial["customer"] = request.GET["customer"]
    if request.method == "GET" and request.GET.get("product"):
        initial["product"] = request.GET["product"]
    form = SaleForm(request.POST or None, request.FILES or None, initial=initial)
    warnings: list[dict] = []
    if request.method == "POST" and form.is_valid():
        data = form.service_data()
        warnings = sale_warnings(data)
        if warnings and request.POST.get("confirm_warnings") != "1":
            messages.warning(
                request, "چند مورد مشکوک پیدا شد؛ بررسی کنید و اگر درست است تیک تأیید را بزنید."
            )
        else:
            try:
                sale = create_sale(data)
                messages.success(request, f"فروش #{sale.pk} ثبت شد و مشتری و پورسانت آن ذخیره شد.")
                if request.POST.get("save_print") == "1":
                    return redirect(f"{reverse('ledger:sale_invoice', args=[sale.pk])}?print=1")
                return redirect("ledger:sale_detail", pk=sale.pk)
            except LedgerError as exc:
                form.add_error(None, str(exc))
    return render(
        request,
        "ledger/sale_form.html",
        {
            "form": form,
            "title": "ثبت فروش جدید",
            "is_edit": False,
            "warnings": warnings,
            "product_names": _product_names(),
            "customer_names": Customer.objects.filter(is_deleted=False).values_list("name", flat=True)[:500],
        },
    )


def sale_detail(request, pk: int):
    sale = get_object_or_404(
        Sale.objects.select_related("customer", "seller", "product", "source_import_page")
        .prefetch_related("items"), pk=pk
    )
    payments = sale.payments.select_related("pos").filter(is_void=False)
    installments = sale.installments.prefetch_related("allocations").all()
    return render(
        request,
        "ledger/sale_detail.html",
        {
            "sale": sale,
            "payments": payments,
            "installments": installments,
            "audit_logs": AuditLog.objects.filter(entity="sale", object_id=str(pk))[:12],
        },
    )


@require_http_methods(["GET", "POST"])
def sale_edit(request, pk: int):
    sale = get_object_or_404(Sale, pk=pk)
    form = SaleForm(request.POST or None, request.FILES or None, initial=SaleForm.from_sale(sale).initial)
    warnings: list[dict] = []
    if request.method == "POST" and form.is_valid():
        data = form.service_data()
        warnings = sale_warnings(data, exclude_sale_id=sale.pk)
        if warnings and request.POST.get("confirm_warnings") != "1":
            messages.warning(request, "چند مورد مشکوک پیدا شد؛ بررسی و تأیید کنید.")
        else:
            try:
                sale = update_sale(sale, data)
                messages.success(request, "فروش اصلاح شد و تغییر در تاریخچه ثبت گردید.")
                if request.POST.get("save_print") == "1":
                    return redirect(f"{reverse('ledger:sale_invoice', args=[sale.pk])}?print=1")
                return redirect("ledger:sale_detail", pk=sale.pk)
            except LedgerError as exc:
                form.add_error(None, str(exc))
    return render(
        request,
        "ledger/sale_form.html",
        {
            "form": form,
            "title": f"اصلاح فروش #{sale.pk}",
            "is_edit": True,
            "sale": sale,
            "warnings": warnings,
            "product_names": _product_names(),
            "customer_names": Customer.objects.filter(is_deleted=False).values_list("name", flat=True)[:500],
        },
    )


def _invoice_sale(pk: int) -> Sale:
    return get_object_or_404(
        Sale.objects.select_related("customer", "seller", "product").prefetch_related("items"),
        pk=pk,
    )


@require_GET
def sale_invoice(request, pk: int):
    sale = _invoice_sale(pk)
    shop = AppSettings.load()
    return render(
        request,
        "ledger/sale_invoice.html",
        {
            "sale": sale,
            "shop": shop,
            "auto_print": request.GET.get("print") == "1",
            "rubika_ready": bool((shop.rubika_token or "").strip()),
            "rubika_chats": request.session.pop(f"rubika_chats_{pk}", None),
            "invoice_caption": rubika.caption(sale, shop),
            "rubika_web": "https://web.rubika.ir",
        },
    )


@require_GET
def sale_proforma(request, pk: int):
    """پیش‌فاکتور A5: نسخهٔ قیمت‌گذاری برای مشتری، جدا از سند فروش."""
    sale = _invoice_sale(pk)
    shop = AppSettings.load()
    return render(
        request,
        "ledger/sale_proforma.html",
        {
            "sale": sale,
            "shop": shop,
            "auto_print": request.GET.get("print") == "1",
        },
    )


@require_GET
def sale_invoice_pdf(request, pk: int):
    sale = _invoice_sale(pk)
    try:
        payload = rubika.html_to_pdf(rubika.invoice_html(sale, AppSettings.load()))
    except rubika.RubikaError as exc:
        messages.error(request, str(exc))
        return redirect("ledger:sale_invoice", pk=pk)
    # در نسخه دسکتاپ فایل واقعاً در پوشه Downloads ذخیره می‌شود (نه باز شدن PDF داخل پنجره).
    return _deliver_file(
        request,
        payload,
        f"hesabdar-invoice-{sale.pk}.pdf",
        "application/pdf",
    )


@require_GET
def sale_contact_vcard(request, pk: int):
    """کارت مخاطب (vCard) از نام و شمارهٔ مشتری؛ با باز کردن آن، مخاطب در گوشی/روبیکا ذخیره می‌شود."""
    sale = _invoice_sale(pk)
    customer = sale.customer
    phone = "".join(
        ch for ch in (customer.phone or "") if ch.isdigit() or ch == "+"
    )
    if not phone:
        messages.error(
            request,
            "برای این مشتری شماره تلفن ثبت نشده است؛ اول شماره را در مشخصات مشتری وارد کنید.",
        )
        return redirect("ledger:sale_invoice", pk=pk)
    name = (customer.name or "").strip() or f"مشتری {customer.pk}"
    vcard = "\r\n".join(
        [
            "BEGIN:VCARD",
            "VERSION:3.0",
            f"FN:{name}",
            f"N:{name};;;;",
            f"TEL;TYPE=CELL:{phone}",
            "END:VCARD",
            "",
        ]
    )
    return _deliver_file(
        request,
        vcard.encode("utf-8"),
        f"contact-{customer.pk}.vcf",
        "text/vcard; charset=utf-8",
    )


@require_POST
def sale_invoice_rubika(request, pk: int):
    sale = _invoice_sale(pk)
    shop = AppSettings.load()
    chat_id = (request.POST.get("chat_id") or "").strip()
    if chat_id and chat_id != (sale.customer.rubika_chat_id or "").strip():
        Customer.objects.filter(pk=sale.customer_id).update(rubika_chat_id=chat_id)
        sale.customer.rubika_chat_id = chat_id
    try:
        result = rubika.send_invoice(sale, shop, shop.rubika_token, chat_id)
    except rubika.RubikaError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(
            request,
            f"فاکتور PDF در روبیکا برای {sale.customer.name} ارسال شد "
            f"({result['bytes']:,} بایت).",
        )
    request.session.pop(f"rubika_chats_{pk}", None)
    return redirect("ledger:sale_invoice", pk=pk)


@require_POST
def sale_invoice_rubika_chats(request, pk: int):
    """گفتگوهای تازهٔ ربات را می‌گیرد تا کاربر chat_id مشتری را از فهرست انتخاب کند."""
    get_object_or_404(Sale, pk=pk)
    shop = AppSettings.load()
    key = f"rubika_chats_{pk}"
    try:
        chats = rubika.recent_chats(shop.rubika_token)
    except rubika.RubikaError as exc:
        request.session.pop(key, None)
        messages.error(request, str(exc))
    else:
        request.session[key] = chats
        if chats:
            messages.info(
                request,
                f"{len(chats)} گفتگوی تازه با ربات پیدا شد؛ چت همین مشتری را انتخاب کنید.",
            )
        else:
            messages.warning(
                request,
                "گفتگویی پیدا نشد؛ ابتدا مشتری در روبیکا یک پیام به ربات شما بفرستد و دوباره بزنید.",
            )
    return redirect("ledger:sale_invoice", pk=pk)


BROADCAST_INTERVAL = 0.4  # فاصلهٔ کوتاه بین پیام‌ها تا روبیکا محدودشان نکند
BROADCAST_MAX_CONSECUTIVE_FAILURES = 3  # بعد از این تعداد خطای پشت‌سرهم، حلقه متوقف می‌شود


def _messenger_channels(shop):
    """کانال‌های پیام‌رسان به ترتیب جایگزینی، با فرستنده و تست اتصال هر کدام."""
    return [
        (
            "روبیکا",
            (shop.rubika_token or "").strip(),
            "rubika_chat_id",
            rubika.send_text,
            rubika.check_connection,
        ),
        (
            "تلگرام",
            (shop.telegram_token or "").strip(),
            "telegram_chat_id",
            messengers.send_telegram_text,
            messengers.check_telegram,
        ),
        (
            "بله",
            (shop.bale_token or "").strip(),
            "bale_chat_id",
            messengers.send_bale_text,
            messengers.check_bale,
        ),
    ]


def _broadcast_page(
    request,
    shop,
    form,
    *,
    results=None,
    stopped_reason: str = "",
    skipped: int = 0,
    connection_results=None,
):
    channels = _messenger_channels(shop)
    return render(
        request,
        "ledger/broadcast.html",
        {
            "form": form,
            "results": results,
            "stopped_reason": stopped_reason,
            "skipped": skipped,
            "connection_results": connection_results,
            "messengers_ready": any(token for _label, token, *_rest in channels),
            "recipients_ready": form.fields["customers"].queryset.count(),
        },
    )


@require_http_methods(["GET", "POST"])
def broadcast(request):
    """ارسال متن تبلیغاتی؛ اگر روبیکا در دسترس نباشد، تلگرام و بعد بله."""
    shop = AppSettings.load()
    channels = [channel for channel in _messenger_channels(shop) if channel[1]]
    form = BroadcastForm(request.POST or None)
    results: list[dict] | None = None
    stopped_reason = ""
    skipped = 0
    no_chat = 0
    if request.method == "POST" and form.is_valid():
        if not channels:
            form.add_error(
                None,
                "هیچ توکن پیام‌رسانی تنظیم نشده است؛ دست‌کم توکن ربات روبیکا یا تلگرام را در تنظیمات ذخیره کنید.",
            )
        else:
            text = form.cleaned_data["text"].strip()
            recipients = list(form.cleaned_data["customers"])
            results = []
            unavailable: set[str] = set()
            consecutive_failures = 0
            for index, customer in enumerate(recipients):
                if index:
                    time.sleep(BROADCAST_INTERVAL)
                delivered = ""
                error = ""
                attempted = False
                for label, channel_token, field, sender, _check in channels:
                    if label in unavailable:
                        continue
                    chat_id = (getattr(customer, field) or "").strip()
                    if not chat_id:
                        continue
                    attempted = True
                    try:
                        sender(channel_token, chat_id, text)
                    except messengers.MessengerUnreachableError as exc:
                        # این کانال از کار افتاده؛ بقیهٔ مشتریان با کانال بعدی امتحان می‌شوند.
                        unavailable.add(label)
                        error = str(exc)
                    except messengers.MessengerError as exc:
                        error = str(exc)
                    else:
                        delivered = label
                        break
                if delivered:
                    consecutive_failures = 0
                    results.append(
                        {
                            "customer": customer,
                            "status": "sent",
                            "channel": delivered,
                            "error": "",
                        }
                    )
                    continue
                if not attempted:
                    # نبود شناسهٔ چت شکست ارسال نیست و سقف خطای پشت‌سرهم را پر نمی‌کند.
                    no_chat += 1
                    results.append(
                        {
                            "customer": customer,
                            "status": "no_chat",
                            "channel": "",
                            "error": "",
                        }
                    )
                    continue
                consecutive_failures += 1
                results.append(
                    {
                        "customer": customer,
                        "status": "failed",
                        "channel": "",
                        "error": error,
                    }
                )
                if len(unavailable) >= len(channels):
                    stopped_reason = (
                        "ارتباط با هیچ‌کدام از پیام‌رسان‌ها برقرار نشد؛ "
                        "ارسال برای بقیهٔ مشتریان متوقف شد."
                    )
                    break
                if consecutive_failures >= BROADCAST_MAX_CONSECUTIVE_FAILURES:
                    stopped_reason = (
                        f"{consecutive_failures} ارسال پشت‌سرهم ناموفق بود؛ "
                        "ادامهٔ ارسال متوقف شد."
                    )
                    break
            sent = sum(1 for row in results if row["status"] == "sent")
            failed = sum(1 for row in results if row["status"] == "failed")
            no_chat = sum(1 for row in results if row["status"] == "no_chat")
            skipped = len(recipients) - len(results)
            summary = f"پیام برای {sent} مشتری ارسال شد"
            if failed:
                summary += f" و {failed} مورد ناموفق بود"
            if no_chat:
                summary += f" و {no_chat} مشتری شناسهٔ چت نداشت"
            if skipped:
                summary += f"؛ {skipped} مشتری ارسال نشد"
            audit(
                "broadcast",
                "",
                "send",
                before={"recipients": [customer.pk for customer in recipients]},
                after={
                    "sent": sent,
                    "failed": failed,
                    "skipped": skipped,
                    "no_chat": no_chat,
                    "stopped": stopped_reason,
                    "channels": [label for label, *_ in channels],
                    "text": text[:200],
                },
            )
            if stopped_reason:
                messages.warning(request, f"{summary}. {stopped_reason}")
            elif failed:
                messages.warning(request, summary + ".")
            else:
                messages.success(request, summary + ".")
    return _broadcast_page(
        request,
        shop,
        form,
        results=results,
        stopped_reason=stopped_reason,
        skipped=skipped,
    )


@require_http_methods(["GET", "POST"])
def broadcast_test(request):
    """تست اتصال توکن‌های ذخیره‌شده؛ بدون ارسال پیام و بدون نیاز به شناسهٔ چت."""
    shop = AppSettings.load()
    connection_results = []
    for label, token, _field, _sender, check in _messenger_channels(shop):
        if not token:
            connection_results.append(
                {
                    "label": label,
                    "status": "missing",
                    "detail": "توکن تنظیم نشده است؛ در تنظیمات ذخیره کنید.",
                }
            )
            continue
        try:
            info = check(token)
        except messengers.MessengerUnreachableError as exc:
            connection_results.append(
                {"label": label, "status": "error", "detail": f"در دسترس نیست — {exc}"}
            )
        except messengers.MessengerError as exc:
            connection_results.append(
                {"label": label, "status": "error", "detail": str(exc)}
            )
        else:
            name = str((info or {}).get("bot") or "").strip()
            detail = "در دسترس است"
            if name:
                detail += f" (ربات {name})"
            connection_results.append(
                {"label": label, "status": "ok", "detail": detail + "."}
            )
    return _broadcast_page(
        request, shop, BroadcastForm(), connection_results=connection_results
    )


@require_http_methods(["GET", "POST"])
def sale_return(request, pk: int):
    sale = get_object_or_404(Sale.objects.select_related("customer"), pk=pk)
    if request.method == "POST":
        if request.POST.get("confirm") != "1":
            messages.error(request, "برای برگشت فروش باید تأیید صریح بدهید.")
            return redirect("ledger:sale_detail", pk=pk)
        try:
            change_sale_status(sale, Sale.Status.RETURNED)
            messages.success(request, "فروش برگشت خورد و اثر آن روی پورسانت ثبت شد.")
        except LedgerError as exc:
            messages.error(request, str(exc))
        return redirect("ledger:sale_detail", pk=pk)
    return render(
        request,
        "ledger/confirm.html",
        {
            "title": "برگشت فروش",
            "message": f"فروش {sale.product_name} برای {sale.customer.name} برگشت بخورد؟ این کار پورسانت مربوطه را نیز برگشت می‌دهد.",
            "action_url": reverse("ledger:sale_return", args=[sale.pk]),
            "back_url": reverse("ledger:sale_detail", args=[sale.pk]),
        },
    )


def payment_list(request):
    qs = _filter_payments(request)
    page_obj = _paginate(request, qs)
    context = {
        "page_obj": page_obj,
        "payments": page_obj.object_list,
        "total": _sum(qs, "amount"),
        "pos_devices": PosDevice.objects.filter(active=True),
        "customers": Customer.objects.filter(is_deleted=False),
        "range_label": _date_label(*_date_range(request)),
        "unlinked_count": Payment.objects.filter(sale__isnull=True, is_void=False).count(),
    }
    return render(request, "ledger/payment_list.html", context)


@require_http_methods(["GET", "POST"])
def payment_create(request):
    initial = {
        "paid_date": format_jalali(timezone.localdate()),
        "paid_time": timezone.localtime().strftime("%H:%M"),
    }
    if request.GET.get("sale"):
        sale = Sale.objects.filter(pk=request.GET["sale"]).first()
        if sale:
            initial.update({"customer": sale.customer_id, "sale": sale.pk, "amount": sale.remaining_amount})
    elif request.GET.get("customer"):
        initial["customer"] = request.GET["customer"]
    target_installment = None
    if request.GET.get("installment"):
        target_installment = (
            Installment.objects.select_related("sale__customer")
            .prefetch_related("allocations")
            .filter(pk=request.GET["installment"])
            .first()
        )
        if target_installment and target_installment.remaining_amount > 0:
            initial.update(
                {
                    "customer": target_installment.sale.customer_id,
                    "sale": target_installment.sale_id,
                    "amount": target_installment.remaining_amount,
                }
            )
    if not target_installment and request.method == "POST" and request.POST.get("installment_id"):
        target_installment = (
            Installment.objects.select_related("sale__customer")
            .prefetch_related("allocations")
            .filter(pk=request.POST["installment_id"])
            .first()
        )
    prefill = request.session.pop("payment_prefill", None)
    if prefill:
        initial.update(
            {
                "amount": prefill.get("amount") or initial.get("amount"),
                "paid_date": format_jalali(
                    date.fromisoformat(prefill["parsed_date"])
                    if prefill.get("parsed_date")
                    else timezone.localdate()
                ),
                "paid_time": prefill.get("time_text") or initial["paid_time"],
                "pos_name": prefill.get("pos_name", ""),
                "reference": prefill.get("reference", ""),
            }
        )
        messages.info(request, "فرم از روی رسید پر شد؛ لطفاً قبل از ذخیره بررسی و تأیید کنید.")
    form = PaymentForm(request.POST or None, request.FILES or None, initial=initial)
    warnings: list[dict] = []
    if request.method == "POST" and form.is_valid():
        data = form.service_data()
        warnings = payment_warnings(data)
        if warnings and request.POST.get("confirm_warnings") != "1":
            messages.warning(request, "چند مورد مشکوک پیدا شد؛ بررسی و تأیید کنید.")
        else:
            try:
                manual_allocations = None
                target_id = request.POST.get("installment_id")
                if target_id:
                    target = Installment.objects.filter(
                        pk=target_id, sale=data.get("sale")
                    ).first()
                    if not target:
                        raise LedgerError("قسط انتخاب‌شده به فروش این پرداخت تعلق ندارد.")
                    manual_allocations = {target.pk: data["amount"]}
                payment = create_payment(
                    data,
                    confirm_duplicate=form.cleaned_data.get("confirm_duplicate", False),
                    confirm_overpay=form.cleaned_data.get("confirm_overpay", False),
                    manual_allocations=manual_allocations,
                )
                messages.success(request, "پرداخت ثبت شد.")
                if payment.sale_id:
                    return redirect("ledger:sale_detail", pk=payment.sale_id)
                return redirect("ledger:payment_list")
            except DuplicatePaymentError as exc:
                form.add_error("confirm_duplicate", str(exc))
            except LedgerError as exc:
                form.add_error(None, str(exc))
    return render(
        request,
        "ledger/payment_form.html",
        {
            "form": form,
            "title": "ثبت پرداخت جدید",
            "is_edit": False,
            "warnings": warnings,
            "prefill": prefill,
            "target_installment": target_installment,
        },
    )


@require_http_methods(["GET", "POST"])
def payment_edit(request, pk: int):
    payment = get_object_or_404(Payment, pk=pk)
    if payment.is_void:
        messages.error(request, "پرداخت برگشت‌خورده قابل ویرایش نیست.")
        return redirect("ledger:payment_list")
    initial = {
        "customer": payment.customer_id,
        "sale": payment.sale_id,
        "amount": payment.amount,
        "paid_date": format_jalali(payment.paid_at),
        "paid_time": format_time(payment.paid_at),
        "method": payment.method,
        "pos": payment.pos_id,
        "pos_name": payment.pos_name,
        "reference": payment.reference,
        "note": payment.note,
    }
    form = PaymentForm(request.POST or None, request.FILES or None, initial=initial)
    warnings: list[dict] = []
    if request.method == "POST" and form.is_valid():
        data = form.service_data()
        warnings = payment_warnings(data, exclude_payment_id=payment.pk)
        if warnings and request.POST.get("confirm_warnings") != "1":
            messages.warning(request, "چند مورد مشکوک پیدا شد؛ بررسی و تأیید کنید.")
        else:
            try:
                update_payment(payment, data)
                messages.success(request, "پرداخت اصلاح شد.")
                return redirect("ledger:payment_list")
            except LedgerError as exc:
                form.add_error(None, str(exc))
    return render(
        request,
        "ledger/payment_form.html",
        {
            "form": form,
            "title": f"اصلاح پرداخت #{payment.pk}",
            "is_edit": True,
            "payment": payment,
            "warnings": warnings,
        },
    )


@require_http_methods(["GET", "POST"])
def payment_void(request, pk: int):
    payment = get_object_or_404(Payment, pk=pk)
    if request.method == "POST":
        if request.POST.get("confirm") != "1":
            messages.error(request, "برگشت پرداخت نیاز به تأیید صریح دارد.")
            return redirect("ledger:payment_list")
        void_payment(payment)
        messages.success(request, "پرداخت برگشت خورد؛ تخصیص اقساط آزاد شد.")
        return redirect("ledger:payment_list")
    return render(
        request,
        "ledger/confirm.html",
        {
            "title": "برگشت پرداخت",
            "message": "این پرداخت برگشت بخورد؟ تخصیص آن به اقساط نیز حذف می‌شود.",
            "action_url": reverse("ledger:payment_void", args=[payment.pk]),
            "back_url": reverse("ledger:payment_list"),
        },
    )


@require_http_methods(["GET", "POST"])
def payment_link(request, pk: int):
    payment = get_object_or_404(Payment, pk=pk)
    sales = Sale.objects.filter(customer=payment.customer).exclude(status=Sale.Status.RETURNED)
    if request.method == "POST":
        sale = get_object_or_404(Sale, pk=request.POST.get("sale"))
        try:
            link_payment(payment, sale)
            messages.success(request, "پرداخت به فروش متصل شد.")
            return redirect("ledger:sale_detail", pk=sale.pk)
        except LedgerError as exc:
            messages.error(request, str(exc))
    return render(
        request,
        "ledger/payment_link.html",
        {"payment": payment, "sales": sales, "title": "اتصال پرداخت به فروش"},
    )


@require_http_methods(["GET", "POST"])
def receipt_scan(request):
    profile = AiProfile.objects.filter(active=True).first()
    if not profile:
        messages.error(request, "ابتدا در تنظیمات هوش مصنوعی یک پروفایل فعال بسازید.")
        return redirect("ledger:ai_settings")
    if request.method == "POST":
        image = request.FILES.get("image")
        if not image:
            messages.error(request, "عکس رسید را انتخاب کنید.")
        else:
            try:
                prefill = receipt_prefill(profile, image)
                request.session["payment_prefill"] = prefill
                return redirect("ledger:payment_create")
            except ai.AIError as exc:
                messages.error(request, str(exc))
    return render(request, "ledger/receipt_scan.html")


def customer_list(request):
    qs = Customer.objects.filter(is_deleted=False).annotate(
        sale_count=Count("sales", distinct=True),
        payment_count=Count("payments", distinct=True),
    )
    query = request.GET.get("q", "").strip()
    if query:
        qs = qs.filter(
            Q(name_norm__icontains=name_key(query))
            | Q(phone__icontains=normalize_text(query))
        )
    return render(request, "ledger/customer_list.html", {"customers": qs, "query": query})


@require_http_methods(["GET", "POST"])
def customer_create(request):
    form = CustomerForm(request.POST or None)
    warnings: list[dict] = []
    if request.method == "POST" and form.is_valid():
        name = form.cleaned_data["name"]
        existing = list(
            Customer.objects.filter(is_deleted=False).values_list("name", flat=True)
        )
        for match in similar_names(name, existing, limit=4):
            warnings.append(
                {
                    "code": "similar_customer",
                    "message": f"مشتری مشابه از قبل وجود دارد: «{match}». اگر همان است، به‌جای ثبت جدید از آن استفاده کنید.",
                }
            )
        if warnings and request.POST.get("confirm_warnings") != "1":
            messages.warning(request, "مشتری مشابه پیدا شد؛ اگر واقعاً جدید است تأیید کنید.")
        else:
            customer = form.save()
            messages.success(request, "مشتری ثبت شد.")
            return redirect("ledger:customer_detail", pk=customer.pk)
    return render(
        request,
        "ledger/simple_form.html",
        {"form": form, "title": "مشتری جدید", "warnings": warnings},
    )


def customer_detail(request, pk: int):
    customer = get_object_or_404(Customer, pk=pk)
    totals = customer_totals(customer)
    sales = customer.sales.select_related("seller").order_by("-sale_datetime")
    payments = customer.payments.filter(is_void=False).select_related("pos").order_by("-paid_at")
    installments = (
        Installment.objects.filter(sale__customer=customer)
        .select_related("sale")
        .prefetch_related("allocations")
        .exclude(sale__status=Sale.Status.RETURNED)
    )
    return render(
        request,
        "ledger/customer_detail.html",
        {"customer": customer, "totals": totals, "sales": sales, "payments": payments, "installments": installments},
    )


@require_http_methods(["GET", "POST"])
def customer_edit(request, pk: int):
    customer = get_object_or_404(Customer, pk=pk)
    form = CustomerForm(request.POST or None, instance=customer)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "اطلاعات مشتری به‌روزرسانی شد.")
        return redirect("ledger:customer_detail", pk=customer.pk)
    return render(request, "ledger/simple_form.html", {"form": form, "title": "ویرایش مشتری"})


def customer_suggest(request):
    """پیشنهاد مشتری‌های مشابه هنگام تایپ (تحمل غلط املایی و پیشوند آقای/خانم)."""
    query = (request.GET.get("q") or "").strip()
    if len(query) < 2:
        return JsonResponse({"suggestions": []})
    customers = {
        customer.name: customer
        for customer in Customer.objects.filter(is_deleted=False).only("id", "name", "phone")
    }
    suggestions = [
        {
            "id": customers[name].pk,
            "name": name,
            "phone": customers[name].phone,
            "url": reverse("ledger:customer_detail", args=[customers[name].pk]),
        }
        for name in similar_names(query, customers.keys(), limit=6)
    ]
    return JsonResponse({"suggestions": suggestions})


@require_http_methods(["GET", "POST"])
def customer_merge(request):
    form = MergeCustomersForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            counts = merge_customers(
                form.cleaned_data["source"], form.cleaned_data["target"]
            )
            messages.success(
                request,
                f"ادغام انجام شد: {counts['sales']} فروش، {counts['payments']} پرداخت، "
                f"{counts['cheques']} چک و {counts['import_rows']} ردیف ورود از عکس منتقل شد.",
            )
            return redirect("ledger:customer_detail", pk=form.cleaned_data["target"].pk)
        except LedgerError as exc:
            form.add_error(None, str(exc))
    return render(
        request, "ledger/simple_form.html", {"form": form, "title": "ادغام دو مشتری"}
    )


@require_POST
def customer_delete(request, pk: int):
    customer = get_object_or_404(Customer, pk=pk)
    try:
        move_to_trash(TrashEntry.Entity.CUSTOMER, customer)
        messages.success(request, "مشتری به سطل بازیافت منتقل شد؛ تا ۳۰ روز قابل بازگردانی است.")
    except LedgerError as exc:
        messages.error(request, str(exc))
    return redirect("ledger:customer_list")


@require_POST
def product_delete(request, pk: int):
    product = get_object_or_404(Product, pk=pk)
    move_to_trash(TrashEntry.Entity.PRODUCT, product)
    messages.success(request, "کالا به سطل بازیافت منتقل شد؛ تا ۳۰ روز قابل بازگردانی است.")
    return redirect("ledger:product_list")


def trash_page(request):
    # پاک‌سازی خودکار فقط با دکمهٔ «پاک کردن سابقه‌های منقضی» انجام می‌شود تا شمارش درست بماند.
    entries = list(TrashEntry.objects.filter(restored_at__isnull=True))
    return render(
        request,
        "ledger/trash.html",
        {
            "entries": entries,
            "expired_count": sum(1 for entry in entries if entry.is_expired),
        },
    )


@require_POST
def trash_restore(request, pk: int):
    entry = get_object_or_404(TrashEntry, pk=pk)
    try:
        restore_from_trash(entry)
        messages.success(request, f"«{entry.label}» بازگردانده شد.")
    except LedgerError as exc:
        messages.error(request, str(exc))
    return redirect("ledger:trash")


@require_POST
def trash_purge(request):
    count = purge_expired_trash()
    messages.success(request, f"{count} سابقه منقضی از سطل بازیافت پاک شد.")
    return redirect("ledger:trash")


def attention(request):
    """همه موارد باز و نیازمند رسیدگی در یک صفحه، با دکمه رفع سریع."""
    today = timezone.localdate()
    items: list[dict] = []

    for payment in Payment.objects.filter(sale__isnull=True, is_void=False).select_related("customer")[:20]:
        items.append(
            {
                "kind": "unlinked_payment",
                "severity": "warn",
                "title": f"پرداخت بدون فروش — {payment.customer.name}",
                "detail": f"{payment.amount:,.0f} در {format_jalali(payment.paid_at)}",
                "link": reverse("ledger:payment_link", args=[payment.pk]),
                "action": "اتصال به فروش",
            }
        )

    for page in ImportPage.objects.filter(rows__status=ImportRow.Status.PENDING).distinct()[:20]:
        count = page.rows.filter(status=ImportRow.Status.PENDING).count()
        items.append(
            {
                "kind": "import_pending",
                "severity": "info",
                "title": f"ردیف تأییدنشده عکس — {page}",
                "detail": f"{count} ردیف در انتظار تأیید شماست",
                "link": reverse("ledger:import_review", args=[page.pk]),
                "action": "بررسی و تأیید",
            }
        )

    seen: dict[tuple, Payment] = {}
    for payment in Payment.objects.filter(is_void=False).select_related("customer").order_by("paid_at")[:800]:
        key = (payment.customer_id, payment.amount, payment.paid_at.date())
        other = seen.get(key)
        if other and abs((payment.paid_at - other.paid_at).total_seconds()) <= 600:
            items.append(
                {
                    "kind": "duplicate_payment",
                    "severity": "danger",
                    "title": f"احتمال پرداخت تکراری — {payment.customer.name}",
                    "detail": f"دو پرداخت {payment.amount:,.0f} نزدیک به هم",
                    "link": f"{reverse('ledger:payment_list')}?customer={payment.customer_id}",
                    "action": "بررسی پرداخت‌ها",
                }
            )
        seen[key] = payment

    overdue = [
        item
        for item in Installment.objects.select_related("sale__customer")
        .prefetch_related("allocations")
        .exclude(sale__status=Sale.Status.RETURNED)
        .exclude(sale__installments_owner=Sale.InstallmentOwner.PARTNER)
        if item.is_overdue
    ]
    for item in overdue[:20]:
        items.append(
            {
                "kind": "overdue_installment",
                "severity": "danger",
                "title": f"قسط معوق — {item.sale.customer.name}",
                "detail": f"قسط {item.number}، مانده {item.remaining_amount:,.0f}، سررسید {format_jalali(item.due_date)}",
                "link": f"{reverse('ledger:payment_create')}?installment={item.pk}",
                "action": "ثبت پرداخت",
            }
        )
    if len(overdue) > 20:
        items.append(
            {
                "kind": "overdue_installment_more",
                "severity": "danger",
                "title": f"{len(overdue) - 20} قسط معوق دیگر",
                "detail": "فهرست کامل در صفحه اقساط",
                "link": f"{reverse('ledger:installment_list')}?status=overdue",
                "action": "همه اقساط معوق",
            }
        )

    for sale in Sale.objects.filter(payment_type=Sale.PaymentType.INSTALLMENT).exclude(
        status=Sale.Status.RETURNED
    )[:200]:
        total = sum((item.amount for item in sale.installments.all()), Decimal("0.00"))
        expected = sale.total_amount - sale.down_payment
        if not sale.installments.exists():
            items.append(
                {
                    "kind": "missing_plan",
                    "severity": "danger",
                    "title": f"فروش اقساطی بدون برنامه — {sale.customer.name}",
                    "detail": f"{sale.product_name} جدول اقساط ندارد",
                    "link": f"{reverse('ledger:sale_edit', args=[sale.pk])}",
                    "action": "ساخت برنامه اقساط",
                }
            )
        elif total != expected:
            items.append(
                {
                    "kind": "plan_mismatch",
                    "severity": "warn",
                    "title": f"جمع اقساط با مانده فروش نمی‌خواند — {sale.customer.name}",
                    "detail": f"جمع اقساط {total:,.0f} ولی مانده {expected:,.0f}",
                    "link": f"{reverse('ledger:sale_detail', args=[sale.pk])}",
                    "action": "بررسی فروش",
                }
            )

    for cheque in Cheque.objects.filter(status=Cheque.Status.RECEIVED, due_date__lte=today).select_related("customer")[:20]:
        items.append(
            {
                "kind": "cheque_due",
                "severity": "warn",
                "title": f"چک سررسید‌رسیده — {cheque.customer.name}",
                "detail": f"چک {cheque.number}، مبلغ {cheque.amount:,.0f}",
                "link": reverse("ledger:cheque_list"),
                "action": "واریز چک",
            }
        )

    for item in MyInstallment.objects.filter(status=MyInstallment.Status.OPEN, due_date__lt=today)[:20]:
        items.append(
            {
                "kind": "my_installment_overdue",
                "severity": "warn",
                "title": f"قسط خودم عقب افتاده — {item.title}",
                "detail": f"مانده {item.remaining_amount:,.0f}، سررسید {format_jalali(item.due_date)}",
                "link": reverse("ledger:my_installment_list") + "?status=overdue",
                "action": "پرداخت قسط",
            }
        )

    for reminder in commission_payout_reminders():
        if not reminder["ready"]:
            # یادآوری پورسانت فقط از زمان دریافت (اول ماه بعد) نمایش داده می‌شود.
            continue
        items.append(
            {
                "kind": "commission_due",
                "severity": "warn",
                "title": f"پورسانت {reminder['label']} آماده دریافت است",
                "detail": (
                    f"مانده {reminder['amount']:,.0f} — از "
                    f"{format_jalali(reminder['due_date'])} (اول ماه بعد)"
                ),
                "link": reverse("ledger:commission_statement"),
                "action": "ثبت دریافت پورسانت",
            }
        )

    counts: dict[str, int] = {}
    for item in items:
        counts[item["kind"]] = counts.get(item["kind"], 0) + 1
    counts["plan_issues"] = counts.get("plan_mismatch", 0) + counts.get("missing_plan", 0)
    return render(
        request,
        "ledger/attention.html",
        {"items": items, "counts": counts, "today": today},
    )


@require_http_methods(["GET", "POST"])
def trust_account(request):
    """حساب امانی مشترک: پولی که وارد حساب می‌شود و بعد به چند جا منتقل می‌شود."""
    account = MoneyAccount.load()
    form = MoneyMovementForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            movement = record_trust_movement(
                account,
                direction=form.cleaned_data["direction"],
                person=form.cleaned_data.get("person"),
                person_name=form.cleaned_data.get("person_name", ""),
                amount=form.cleaned_data["amount"],
                method=form.cleaned_data["method"],
                movement_date=form.cleaned_data.get("movement_date"),
                reference=form.cleaned_data.get("reference", ""),
                note=form.cleaned_data.get("note", ""),
                category=form.cleaned_data.get("category") or MoneyMovement.Category.OTHER,
                needs_review=form.cleaned_data.get("needs_review", False),
            )
        except LedgerError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(
                request,
                f"ثبت شد: {movement.get_direction_display()} "
                f"{movement.amount:,.0f} برای {movement.person_label}.",
            )
            return redirect("ledger:trust_account")
    running = Decimal("0.00")
    rows = []
    for movement in account.movements.select_related("person").order_by(
        "movement_date", "pk"
    ):
        running += movement.signed_amount
        movement.balance_after = running
        rows.append(movement)
    commission = commission_totals()
    summary = trust_movement_summary(account)
    due_commission = money(commission["due_unpaid"])
    legacy_rows = legacy_commission_rows()
    legacy_outstanding = commission["legacy_outstanding"]
    # «مانده حساب» یعنی چیزی که همکار به من بدهکار است: پورسانت سررسیدشدهٔ
    # پرداخت‌نشده + پورسانت‌های قدیمی/برج پرداخت‌نشده + طلب‌هایی که ثبت کرده‌ام.
    return render(
        request,
        "ledger/trust.html",
        {
            "account": account,
            "form": form,
            "summary": summary,
            "commission": commission,
            "due_commission": due_commission,
            "legacy_rows": legacy_rows,
            "legacy_outstanding": legacy_outstanding,
            "receivable": money(due_commission + legacy_outstanding + summary["owed"]),
            "payout_reminders": commission_payout_reminders(months_back=36),
            "movements": list(reversed(rows[-200:])),
        },
    )


@require_POST
def trust_movement_delete(request, pk: int):
    movement = get_object_or_404(
        MoneyMovement.objects.select_related("account", "person"), pk=pk
    )
    if request.POST.get("confirm") != "1":
        messages.error(request, "حذف حرکت حساب نیاز به تأیید صریح دارد.")
        return redirect("ledger:trust_account")
    try:
        delete_trust_movement(movement)
    except LedgerError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "حرکت حساب حذف شد و در تاریخچه ثبت شد.")
    return redirect("ledger:trust_account")


@require_http_methods(["GET", "POST"])
def day_close(request):
    pos_names = list(PosDevice.objects.filter(active=True).values_list("name", flat=True))
    pos_names.append("بدون پوز")
    initial = {"close_date": format_jalali(timezone.localdate())}
    form = DayCloseForm(pos_names, request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        save_day_close(
            form.cleaned_data["close_date"],
            form.reported(),
            note=form.cleaned_data.get("note", ""),
        )
        messages.success(request, "بستن روز ذخیره شد؛ اختلاف‌ها با تراکنش‌های ثبت‌شده مقایسه شدند.")
        return redirect("ledger:day_close")

    preview_day = timezone.localdate()
    if request.method == "POST":
        preview_day = form.cleaned_data.get("close_date") if form.is_bound and form.is_valid() else preview_day
    elif request.GET.get("date"):
        preview_day = parse_jalali_date(request.GET["date"]) or preview_day
    open_items = {
        "unlinked": Payment.objects.filter(
            sale__isnull=True, is_void=False, paid_at__date=preview_day
        ).count(),
        "due_installments": sum(
            1
            for item in Installment.objects.filter(due_date=preview_day).prefetch_related("allocations")
            if item.remaining_amount > 0
        ),
        "pending_rows": ImportRow.objects.filter(
            status=ImportRow.Status.PENDING, page__created_at__date=preview_day
        ).count(),
        "cheques": Cheque.objects.filter(
            status=Cheque.Status.RECEIVED, due_date=preview_day
        ).count(),
    }
    return render(
        request,
        "ledger/day_close.html",
        {
            "form": form,
            "preview": day_close_lines(preview_day),
            "preview_day": preview_day,
            "preview_label": format_jalali(preview_day, "long"),
            "open_items": open_items,
            "closes": DayClose.objects.all()[:12],
        },
    )


@require_POST
def period_lock(request):
    try:
        year = int(request.POST.get("year"))
        month = int(request.POST.get("month"))
    except (TypeError, ValueError):
        messages.error(request, "ماه معتبر نیست.")
        return redirect("ledger:commission_statement")
    if not 1 <= month <= 12:
        messages.error(request, "ماه معتبر نیست.")
        return redirect("ledger:commission_statement")
    obj, _ = PeriodLock.objects.update_or_create(
        year=year,
        month=month,
        defaults={"active": True, "unlocked_at": None, "unlock_reason": ""},
    )
    audit("period_lock", obj.pk, "lock", None, {"year": year, "month": month})
    messages.success(request, f"دوره {obj.label} قفل شد.")
    return redirect("ledger:commission_statement")


@require_http_methods(["GET", "POST"])
def period_unlock(request, pk: int):
    lock = get_object_or_404(PeriodLock, pk=pk)
    if not lock.active:
        messages.info(request, "این دوره از قبل باز است.")
        return redirect("ledger:commission_statement")
    form = PeriodUnlockForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        lock.active = False
        lock.unlocked_at = timezone.now()
        lock.unlock_reason = form.cleaned_data["reason"]
        lock.save(update_fields=["active", "unlocked_at", "unlock_reason"])
        audit(
            "period_lock",
            lock.pk,
            "unlock",
            {"active": True},
            {"active": False, "reason": lock.unlock_reason},
        )
        messages.success(request, f"قفل دوره {lock.label} با ثبت دلیل باز شد.")
        return redirect("ledger:commission_statement")
    return render(
        request,
        "ledger/period_unlock.html",
        {"form": form, "lock": lock, "title": f"باز کردن قفل {lock.label}"},
    )


def product_list(request):
    products = Product.objects.filter(is_deleted=False)
    return render(request, "ledger/product_list.html", {"products": products})


@require_http_methods(["GET", "POST"])
def product_create(request):
    form = ProductForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "کالا ثبت شد.")
        return redirect("ledger:product_list")
    return render(request, "ledger/simple_form.html", {"form": form, "title": "کالای جدید"})


@require_GET
def product_suggest(request):
    """پیشنهاد کالا برای ردیف‌های فاکتور: مدل، قیمت فهرست و آخرین قیمت فروش (قابل ویرایش)."""
    query = (request.GET.get("q") or "").strip()
    if len(query) < 2:
        return JsonResponse({"products": []})
    products = {
        product.name: product
        for product in Product.objects.filter(is_deleted=False).only(
            "id", "name", "model", "default_price"
        )
    }
    rows = []
    for name in similar_names(query, products.keys(), limit=6):
        product = products[name]
        last_item = (
            SaleItem.objects.filter(product_name=name)
            .exclude(sale__status=Sale.Status.RETURNED)
            .order_by("-created_at")
            .first()
        )
        rows.append(
            {
                "id": product.pk,
                "name": product.name,
                "model": product.model,
                "price": str(product.default_price),
                "last_price": str(last_item.unit_price) if last_item else "",
            }
        )
    return JsonResponse({"products": rows})


@require_GET
def installment_list(request):
    qs = Installment.objects.select_related("sale__customer").prefetch_related("allocations")
    status_filter = request.GET.get("status", "")
    owner_filter = request.GET.get("owner", "")
    if owner_filter in Sale.InstallmentOwner.values:
        qs = qs.filter(sale__installments_owner=owner_filter)
    else:
        owner_filter = ""
    rows = []
    for item in qs:
        status = installment_status(item)
        if status_filter and status != status_filter:
            continue
        rows.append({"item": item, "status": status})
    page_obj = _paginate(request, rows)
    return render(
        request,
        "ledger/installment_list.html",
        {
            "page_obj": page_obj,
            "rows": page_obj.object_list,
            "status_filter": status_filter,
            "owner_filter": owner_filter,
        },
    )


@require_POST
def sale_installments_owner(request, pk: int):
    """انتقال اقساط یک فروش به همکار یا برگرداندن آن به خودم."""
    sale = get_object_or_404(Sale, pk=pk)
    owner = request.POST.get("owner", "")
    if owner not in Sale.InstallmentOwner.values:
        messages.error(request, "مسئول اقساط انتخاب‌شده معتبر نیست.")
    else:
        before = sale.installments_owner
        if before != owner:
            sale.installments_owner = owner
            sale.save(update_fields=["installments_owner", "updated_at"])
            audit(
                "sale",
                sale.pk,
                "update",
                {"installments_owner": before},
                {"installments_owner": owner},
            )
        messages.success(
            request,
            "اقساط و پیش‌پرداخت این فروش بر عهده همکار ثبت شد."
            if owner == Sale.InstallmentOwner.PARTNER
            else "اقساط این فروش دوباره بر عهده خودم شد.",
        )
    target = request.POST.get("next") or reverse("ledger:installment_list")
    if not url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}):
        target = reverse("ledger:installment_list")
    return redirect(target)


def my_installment_list(request):
    qs = MyInstallment.objects.all()
    status_filter = request.GET.get("status", "")
    if status_filter == "open":
        qs = qs.filter(status=MyInstallment.Status.OPEN)
    elif status_filter == "paid":
        qs = qs.filter(status=MyInstallment.Status.PAID)
    elif status_filter == "overdue":
        qs = [item for item in qs if item.is_overdue]
    page_obj = _paginate(request, qs)
    return render(
        request,
        "ledger/my_installments.html",
        {
            "page_obj": page_obj,
            "rows": page_obj.object_list,
            "status_filter": status_filter,
            "totals": my_installment_totals(),
        },
    )


@require_http_methods(["GET", "POST"])
def my_installment_create(request):
    initial = {"due_date": format_jalali(add_jalali_months(timezone.localdate(), 1)), "count": 1}
    form = MyInstallmentForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            created = create_my_installments(form.rows())
            messages.success(request, f"{len(created)} قسط برای خودم ثبت شد.")
            return redirect("ledger:my_installment_list")
        except LedgerError as exc:
            form.add_error(None, str(exc))
    return render(
        request,
        "ledger/simple_form.html",
        {"form": form, "title": "قسط جدید (بدهی خودم)"},
    )


@require_POST
def my_installment_pay(request, pk: int):
    item = get_object_or_404(MyInstallment, pk=pk)
    try:
        pay_my_installment(item)
        messages.success(request, f"قسط «{item.title}» پرداخت‌شده ثبت شد.")
    except LedgerError as exc:
        messages.error(request, str(exc))
    return redirect("ledger:my_installment_list")


@require_POST
def my_installment_reset(request, pk: int):
    item = get_object_or_404(MyInstallment, pk=pk)
    try:
        reset_my_installment(item)
        messages.success(request, "پرداخت قسط برگشت داده شد.")
    except LedgerError as exc:
        messages.error(request, str(exc))
    return redirect("ledger:my_installment_list")


def cheque_list(request):
    qs = Cheque.objects.select_related("customer", "sale", "pos", "payment")
    status_filter = request.GET.get("status", "")
    if status_filter in Cheque.Status.values:
        qs = qs.filter(status=status_filter)
    page_obj = _paginate(request, qs)
    return render(
        request,
        "ledger/cheque_list.html",
        {
            "page_obj": page_obj,
            "rows": page_obj.object_list,
            "status_filter": status_filter,
            "totals": cheque_totals(),
            "statuses": Cheque.Status.choices,
        },
    )


@require_http_methods(["GET", "POST"])
def cheque_create(request):
    initial = {"due_date": format_jalali(add_jalali_months(timezone.localdate(), 1))}
    if request.GET.get("customer"):
        initial["customer"] = request.GET["customer"]
    form = ChequeForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            cheque = create_cheque(form.service_data())
            messages.success(
                request,
                f"چک {cheque.number} از {cheque.customer.name} ثبت شد؛ با دکمه «واریز به حساب» به پول واریزشده تبدیل می‌شود.",
            )
            return redirect("ledger:cheque_list")
        except LedgerError as exc:
            form.add_error(None, str(exc))
    return render(
        request,
        "ledger/simple_form.html",
        {"form": form, "title": "ثبت چک دریافتی"},
    )


@require_POST
def cheque_deposit(request, pk: int):
    cheque = get_object_or_404(Cheque.objects.select_related("customer"), pk=pk)
    try:
        deposit_cheque(cheque)
        messages.success(
            request,
            f"چک {cheque.number} واریز شد و مبلغ {cheque.amount:,.0f} به‌عنوان پرداخت {cheque.customer.name} به حساب ثبت شد.",
        )
    except LedgerError as exc:
        messages.error(request, str(exc))
    return redirect("ledger:cheque_list")


@require_POST
def cheque_undo(request, pk: int):
    cheque = get_object_or_404(Cheque, pk=pk)
    try:
        undo_cheque_deposit(cheque)
        messages.success(request, "واریز چک لغو شد و پرداخت مربوطه برگشت خورد.")
    except LedgerError as exc:
        messages.error(request, str(exc))
    return redirect("ledger:cheque_list")


@require_POST
def cheque_bounce(request, pk: int):
    cheque = get_object_or_404(Cheque, pk=pk)
    try:
        bounce_cheque(cheque)
        messages.success(request, "چک به‌عنوان برگشتی ثبت شد.")
    except LedgerError as exc:
        messages.error(request, str(exc))
    return redirect("ledger:cheque_list")


def _reminder_text(installment: Installment) -> str:
    sale = installment.sale
    settings = AppSettings.load()
    due = format_jalali(installment.due_date, "long")
    return (
        f"سلام {sale.customer.name} عزیز،\n"
        f"یادآوری می‌شود قسط شماره {installment.number} خرید {sale.product_name} "
        f"به مبلغ {installment.remaining_amount:,.0f} {settings.get_currency_display()} "
        f"در تاریخ {due} سررسید است.\n"
        f"با تشکر، {settings.store_name}"
        + (f"\n{settings.store_phone}" if settings.store_phone else "")
    )


@require_http_methods(["GET", "POST"])
def reminder(request, pk: int):
    installment = get_object_or_404(
        Installment.objects.select_related("sale__customer"), pk=pk
    )
    text = _reminder_text(installment)
    profile = AiProfile.objects.filter(active=True).first()
    if request.method == "POST":
        form = ReminderForm(request.POST)
        if form.is_valid():
            text = form.cleaned_data.get("custom_text") or text
            if request.POST.get("rewrite") == "1" and profile:
                try:
                    text = ai.rewrite_reminder(profile, text)
                    messages.success(request, "متن با هوش مصنوعی بازنویسی شد؛ قبل از ارسال بررسی کنید.")
                except ai.AIError as exc:
                    messages.error(request, str(exc))
            elif request.POST.get("rewrite") == "1":
                messages.error(request, "پروفایل هوش مصنوعی فعال نیست؛ متن محلی نمایش داده شد.")
    else:
        form = ReminderForm(initial={"custom_text": text})
    return render(
        request,
        "ledger/reminder.html",
        {"installment": installment, "form": form, "text": text, "profile": profile},
    )


def commission_statement(request):
    qs = Sale.objects.select_related("customer", "seller").order_by("sale_datetime")
    start, end = _date_range(request)
    if start:
        qs = qs.filter(sale_datetime__date__gte=start)
    if end:
        qs = qs.filter(sale_datetime__date__lte=end)
    form = CommissionPayoutForm()
    if request.method == "POST" and request.POST.get("month_year"):
        month_form = MonthCommissionPayoutForm(request.POST)
        if month_form.is_valid():
            data = month_form.cleaned_data
            try:
                payout = record_month_commission_payout(
                    year=data["month_year"],
                    month=data["month_month"],
                    amount=data.get("amount"),
                    full=data.get("full", False),
                    paid_at=timezone.localdate(),
                    reference=data.get("reference", ""),
                )
            except LedgerError as exc:
                messages.error(request, str(exc))
            else:
                messages.success(
                    request,
                    f"دریافت پورسانت {MONTHS[data['month_month'] - 1]} {data['month_year']} "
                    f"به مبلغ {payout.amount:,.0f} ثبت شد.",
                )
                return redirect("ledger:commission_statement")
        else:
            messages.error(
                request,
                "برای ثبت پورسانت ماه، مبلغ پرداخت‌شده را وارد کنید یا تیک «پرداخت شد» را بزنید.",
            )
    elif request.method == "POST":
        form = CommissionPayoutForm(request.POST)
        if form.is_valid():
            try:
                payout = record_commission_payout(
                    amount=form.cleaned_data["amount"],
                    paid_at=form.cleaned_data["paid_date"],
                    reference=form.cleaned_data.get("reference", ""),
                    note=form.cleaned_data.get("note", ""),
                )
            except LedgerError as exc:
                messages.error(request, str(exc))
            else:
                messages.success(
                    request,
                    f"دریافت پورسانت {payout.amount:,.0f} ثبت و به فروش‌های قدیمی‌تر تخصیص داده شد.",
                )
                return redirect("ledger:commission_statement")
    total_commission = sum((sale.commission_amount for sale in qs), Decimal("0.00"))
    total_reversed = sum((sale.commission_reversed for sale in qs), Decimal("0.00"))
    totals = commission_totals()
    # جدول ماه‌به‌ماه شامل ماه‌های تسویه‌شده هم هست تا تیک «پرداخت شد» دیده شود.
    today_j = to_jalali_date(timezone.localdate())
    earliest = Sale.objects.order_by("sale_datetime").values_list("sale_datetime", flat=True).first()
    months_back = 12
    if earliest and today_j:
        earliest_j = to_jalali_date(earliest)
        months_back = max(
            months_back,
            (today_j.year - earliest_j.year) * 12 + (today_j.month - earliest_j.month),
        )
    payout_reminders = commission_payout_reminders(
        months_back=min(months_back, 120), include_settled=True
    )
    locks = {(lock.year, lock.month): lock for lock in PeriodLock.objects.all()}
    today_jalali = to_jalali_date(timezone.localdate())
    months = []
    for offset in range(0, 6):
        total = today_jalali.year * 12 + (today_jalali.month - 1) - offset
        year, month = total // 12, total % 12 + 1
        months.append(
            {
                "year": year,
                "month": month,
                "label": f"{MONTHS[month - 1]} {year}",
                "lock": locks.get((year, month)),
            }
        )
    return render(
        request,
        "ledger/commission_statement.html",
        {
            "sales": qs,
            "total_commission": money(total_commission),
            "total_reversed": money(total_reversed),
            "net_commission": money(total_commission - total_reversed),
            "totals": totals,
            "payouts": CommissionPayout.objects.prefetch_related("lines").order_by("-paid_at", "-pk")[:50],
            "settlements": CommissionSettlement.objects.all(),
            "form": form,
            "range_label": _date_label(start, end),
            "months": months,
            "payout_reminders": payout_reminders,
        },
    )


def commission_export(request):
    qs = Sale.objects.select_related("customer", "seller")
    start, end = _date_range(request)
    if start:
        qs = qs.filter(sale_datetime__date__gte=start)
    if end:
        qs = qs.filter(sale_datetime__date__lte=end)
    rows = [
        [
            sale.pk,
            format_jalali(sale.sale_datetime),
            sale.customer.name,
            sale.product_name,
            sale.seller.name,
            sale.total_amount,
            sale.commission_rate,
            sale.commission_base_amount,
            sale.commission_amount,
            sale.commission_reversed,
            sale.net_commission,
            sale.status,
        ]
        for sale in qs
    ]
    totals = commission_totals()
    rows.append(["", "", "", "", "جمع", "", "", "", totals["earned"], totals["reversed"], totals["net"], ""])
    rows.append(["", "", "", "", "دریافت‌شده", "", "", "", totals["paid"], "", totals["unpaid"], "مانده طلب"])
    return _export_rows(
        request,
        "commission-statement.csv",
        [
            "شماره",
            "تاریخ",
            "مشتری",
            "کالا",
            "فروشنده",
            "مبلغ کل",
            "نرخ پورسانت",
            "مبنای محاسبه",
            "پورسانت",
            "برگشتی",
            "پورسانت خالص",
            "وضعیت",
        ],
        rows,
    )


def reports(request):
    sales_qs = _filter_sales(request)
    payments_qs = _filter_payments(request)
    top_products = (
        sales_qs.exclude(status=Sale.Status.RETURNED)
        .values("product_name")
        .annotate(total=Sum("total_amount"), count=Count("id"))
        .order_by("-total")[:10]
    )
    daily = (
        sales_qs.exclude(status=Sale.Status.RETURNED)
        .values("sale_datetime__date")
        .annotate(total=Sum("total_amount"), count=Count("id"))
        .order_by("sale_datetime__date")
    )
    context = {
        "sales_total": _sum(sales_qs, "total_amount"),
        "sales_count": sales_qs.count(),
        "payments_total": _sum(payments_qs, "amount"),
        "payments_count": payments_qs.count(),
        "top_products": top_products,
        "daily": daily,
        "sales": sales_qs[:30],
        "payments": payments_qs[:30],
        "range_label": _date_label(*_date_range(request)),
        "sellers": Seller.objects.filter(active=True),
        "customers": Customer.objects.filter(is_deleted=False),
        "pos_devices": PosDevice.objects.filter(active=True),
    }
    return render(request, "ledger/reports.html", context)


def report_export(request):
    table = request.GET.get("table", "sales")
    if table == "customers":
        rows = []
        for customer in Customer.objects.filter(is_deleted=False).order_by("name"):
            totals = customer_totals(customer)
            rows.append(
                [
                    customer.pk,
                    customer.name,
                    customer.phone,
                    totals["total_sales"],
                    totals["total_paid"],
                    totals["balance"],
                ]
            )
        return _export_rows(
            request,
            "customers.csv",
            ["شماره", "مشتری", "تلفن", "جمع خرید", "جمع پرداخت", "مانده"],
            rows,
        )
    if table == "installments":
        status_labels = {
            "paid": "پرداخت‌شده",
            "overdue": "معوق",
            "partial": "پرداخت جزئی",
            "pending": "در انتظار",
        }
        rows = [
            [
                item.pk,
                item.sale.customer.name,
                item.sale.product_name,
                item.number,
                format_jalali(item.due_date),
                item.amount,
                item.paid_amount,
                item.remaining_amount,
                status_labels.get(installment_status(item), ""),
            ]
            for item in Installment.objects.select_related("sale__customer").prefetch_related(
                "allocations"
            )
        ]
        return _export_rows(
            request,
            "installments.csv",
            ["شماره", "مشتری", "کالا", "قسط", "سررسید", "مبلغ قسط", "پرداخت‌شده", "مانده", "وضعیت"],
            rows,
        )
    if table == "payments":
        qs = _filter_payments(request)
        rows = [
            [
                payment.pk,
                format_jalali(payment.paid_at, "datetime"),
                payment.customer.name,
                payment.sale_id or "مرتبط‌نشده",
                payment.amount,
                payment.get_method_display(),
                payment.pos_name,
                payment.reference,
                "برگشتی" if payment.is_void else "فعال",
            ]
            for payment in qs
        ]
        return _export_rows(
            request,
            "payments.csv",
            ["شماره", "تاریخ و ساعت", "مشتری", "فروش", "مبلغ", "روش", "پوز", "پیگیری", "وضعیت"],
            rows,
        )
    qs = _filter_sales(request)
    rows = [
        [
            sale.pk,
            format_jalali(sale.sale_datetime, "datetime"),
            sale.customer.name,
            sale.customer.phone,
            sale.product_name,
            sale.model,
            sale.seller.name,
            "فروش خودم" if sale.seller_is_self else "همکار",
            sale.total_amount,
            sale.store_profit_percent,
            sale.commission_rate,
            sale.commission_amount,
            sale.commission_reversed,
            sale.get_payment_type_display(),
            sale.get_status_display(),
        ]
        for sale in qs
    ]
    return _export_rows(
        request,
        "sales.csv",
        [
            "شماره",
            "تاریخ",
            "مشتری",
            "تلفن",
            "کالا",
            "مدل",
            "فروشنده",
            "نوع فروشنده",
            "مبلغ کل",
            "سود فروشگاه ٪",
            "پورسانت ٪",
            "پورسانت",
            "برگشتی",
            "نوع پرداخت",
            "وضعیت",
        ],
        rows,
    )


def pos_reconciliation(request):
    qs = Payment.objects.filter(is_void=False).select_related("customer")
    start, end = _date_range(request)
    if start:
        qs = qs.filter(paid_at__date__gte=start)
    if end:
        qs = qs.filter(paid_at__date__lte=end)
    groups = (
        qs.values("pos_name")
        .annotate(total=Sum("amount"), count=Count("id"))
        .order_by("-total")
    )
    context = {
        "groups": groups,
        "payments": qs.order_by("-paid_at")[:200],
        "total": _sum(qs, "amount"),
        "range_label": _date_label(start, end),
        "pos_devices": PosDevice.objects.all(),
    }
    return render(request, "ledger/pos_reconciliation.html", context)


@require_http_methods(["GET", "POST"])
def app_settings(request):
    settings_obj = AppSettings.load()
    if request.method == "POST" and request.POST.get("action") == "recalc_commissions":
        result = recalc_all_commissions()
        messages.success(
            request,
            f"پورسانت {result['changed']} فروش بازمحاسبه شد؛ "
            f"جمع خالص {result['before']:,.0f} → {result['after']:,.0f}.",
        )
        return redirect("ledger:settings")
    # ModelForm هنگام اعتبارسنجی، دادهٔ پاک‌شده را روی instance می‌نویسد؛
    # پس حالت قبلی باید قبل از is_valid خوانده شود، وگرنه تفاوت دیده نمی‌شود.
    previous_mode = settings_obj.operating_mode
    form = SettingsForm(request.POST or None, instance=settings_obj)
    if request.method == "POST" and form.is_valid():
        new_mode = form.cleaned_data.get("operating_mode") or previous_mode
        mode_changed = new_mode != previous_mode
        if mode_changed and request.POST.get("confirm_mode_change") != "1":
            form.add_error(
                None,
                "تغییر حالت کاری (مالک فروشگاه ↔ فروشنده) نیاز به تیک تأیید دارد؛ "
                "با تغییر حالت هیچ داده‌ای حذف یا تبدیل نمی‌شود و سوابق قبلی حالت خودشان را نگه می‌دارند.",
            )
        else:
            if mode_changed:
                from .backup import create_backup

                try:
                    create_backup("manual")
                except LedgerError:
                    # اگر ساخت پشتیبان ممکن نبود، تغییر حالت متوقف نمی‌شود؛
                    # اما در تاریخچه ثبت می‌شود که پشتیبان ساخته نشده است.
                    messages.warning(
                        request,
                        "پشتیبان ایمنی ساخته نشد؛ لطفاً از صفحهٔ پشتیبان‌گیری یک نسخه بگیرید.",
                    )
                audit(
                    "settings",
                    1,
                    "operating_mode_change",
                    {"mode": previous_mode},
                    {"mode": new_mode},
                    source=AuditLog.Source.MANUAL,
                    actor="کاربر محلی",
                )
            form.save()
            messages.success(
                request,
                "تنظیمات ذخیره شد."
                + (" حالت کاری تغییر کرد و پشتیبان ایمنی ساخته شد." if mode_changed else ""),
            )
            return redirect("ledger:settings")
    sellers = list(Seller.objects.all())
    return render(
        request,
        "ledger/settings.html",
        {
            "form": form,
            "sellers": sellers,
            "seller_rows": [
                {
                    "seller": seller,
                    # هر فروشنده دو نرخ دارد: روزهای عادی و (برای خودم) جمعه.
                    "rate": commission_rate(settings_obj, False),
                    "friday_rate": self_friday_rate(settings_obj) if seller.is_self else None,
                    "self_seller": seller.is_self,
                }
                for seller in sellers
            ],
            "pos_devices": PosDevice.objects.all(),
            "settings_obj": settings_obj,
        },
    )


@require_POST
def demo_data(request):
    action = request.POST.get("action")
    if action == "purge":
        if request.POST.get("confirm") != "1":
            messages.error(request, "حذف داده آزمایشی نیاز به تأیید صریح دارد.")
        else:
            counts = purge_demo_data()
            messages.success(
                request,
                f"داده آزمایشی حذف شد ({counts['sales']} فروش و {counts['payments']} پرداخت). داده واقعی دست‌نخورده ماند.",
            )
    elif action == "seed":
        counts = create_demo_data()
        messages.warning(
            request,
            f"داده آزمایشی ساخته شد ({counts['sales']} فروش). پیش از استفاده واقعی آن را حذف کنید.",
        )
    return redirect("ledger:settings")


@require_http_methods(["GET", "POST"])
def seller_create(request):
    form = SellerForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "فروشنده ثبت شد.")
        return redirect("ledger:settings")
    return render(request, "ledger/simple_form.html", {"form": form, "title": "فروشنده جدید"})


@require_http_methods(["GET", "POST"])
def pos_create(request):
    form = PosForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "پوز ثبت شد.")
        return redirect("ledger:settings")
    return render(request, "ledger/simple_form.html", {"form": form, "title": "پوز جدید"})


@require_http_methods(["GET", "POST"])
def ai_settings(request):
    profile = AiProfile.objects.filter(active=True).first() or AiProfile.objects.first()
    form = AiProfileForm(request.POST or None, instance=profile)
    if request.method == "POST" and form.is_valid():
        saved = form.save()
        messages.success(request, "تنظیمات هوش مصنوعی ذخیره شد.")
        if request.POST.get("save_and_test"):
            try:
                result = ai.test_profile(saved)
            except ai.AIError as exc:
                messages.error(request, f"تست اتصال ناموفق بود: {exc}")
            else:
                if result["text_ok"] and result["vision_ok"]:
                    messages.success(request, "تست اتصال: متن و تصویر درست پاسخ دادند.")
                elif result["text_ok"]:
                    messages.warning(
                        request,
                        "تست اتصال: متن پاسخ داد، اما مدل تصویری خطا داد: "
                        + result["vision_error"],
                    )
                else:
                    messages.error(request, "تست اتصال: مدل متنی پاسخ نداد.")
        return redirect("ledger:ai_settings")
    return render(
        request,
        "ledger/ai_settings.html",
        {"form": form, "profile": profile, "masked_key": profile.masked_key if profile else ""},
    )


@require_POST
def ai_test(request):
    profile = AiProfile.objects.filter(active=True).first()
    if not profile:
        messages.error(request, "پروفایل فعالی وجود ندارد.")
        return redirect("ledger:ai_settings")
    try:
        result = ai.test_profile(profile)
        if result["text_ok"] and result["vision_ok"]:
            messages.success(request, "اتصال متنی و تصویری برقرار است.")
        elif result["text_ok"]:
            messages.warning(request, "اتصال متنی برقرار است، اما مدل تصویری پاسخ نداد: " + result["vision_error"])
        else:
            messages.error(request, "اتصال برقرار نشد.")
    except ai.AIError as exc:
        messages.error(request, str(exc))
    return redirect("ledger:ai_settings")


def _selfheal_chat_log(request) -> list[dict]:
    log = request.session.get("selfheal_log") or []
    return [item for item in log if isinstance(item, dict)]


@require_http_methods(["GET", "POST"])
def selfheal(request):
    profile = AiProfile.objects.filter(active=True).first() or AiProfile.objects.first()
    if request.method == "POST":
        message = (request.POST.get("message") or "").strip()
        if not message:
            messages.error(request, "متن مشکل یا سؤال را بنویسید.")
        elif not profile or not (profile.api_key or "").strip():
            messages.error(
                request, "کلید API تنظیم نشده است؛ ابتدا در تنظیمات AI آن را ذخیره کنید."
            )
        else:
            log = _selfheal_chat_log(request)
            try:
                answer = heal.chat(profile, message, log)
            except ai.AIError as exc:
                messages.error(request, f"پاسخ عیب‌یاب دریافت نشد: {exc}")
            else:
                log.append({"role": "user", "content": message})
                log.append(
                    {
                        "role": "assistant",
                        "content": answer["reply"],
                        "actions": answer["actions"],
                    }
                )
                request.session["selfheal_log"] = log[-16:]
        return redirect("ledger:selfheal")
    try:
        snapshot = heal.health_snapshot()
    except Exception as exc:  # noqa: BLE001 - صفحه گزارش نباید خطا بدهد
        snapshot = {
            "ok": False,
            "issues": [{"kind": "system", "title": "گزارش", "detail": str(exc)}],
            "ai": {},
            "database": {},
            "migrations": [],
            "backups": {},
            "media": {},
            "accounts": {},
            "settings": {},
            "log": "",
        }
    chat = []
    for entry in _selfheal_chat_log(request):
        item = dict(entry)
        item["action_specs"] = [
            dict(heal.ACTIONS[name], key=name)
            for name in entry.get("actions") or []
            if name in heal.ACTIONS
        ]
        chat.append(item)
    return render(
        request,
        "ledger/selfheal.html",
        {
            "snapshot": snapshot,
            "chat": chat,
            "profile": profile,
            "action_specs": heal.available_actions(),
        },
    )


@require_POST
def selfheal_action(request):
    name = (request.POST.get("action") or "").strip()
    try:
        outcome = heal.run_action(name)
    except heal.SelfHealError as exc:
        messages.error(request, str(exc))
    except Exception as exc:  # noqa: BLE001 - خطا به کاربر نشان داده می‌شود
        messages.error(request, f"تعمیر انجام نشد: {exc}")
    else:
        messages.success(request, f"«{outcome['label']}» اجرا شد: {outcome['summary']}")
    return redirect("ledger:selfheal")


def import_list(request):
    pages = ImportPage.objects.all()[:100]
    return render(
        request,
        "ledger/import_list.html",
        {"pages": pages, "profile": AiProfile.objects.filter(active=True).first()},
    )


@require_http_methods(["GET", "POST"])
def import_upload(request):
    if request.method == "POST":
        files = request.FILES.getlist("images")
        profile = AiProfile.objects.filter(active=True).first()
        if not files:
            messages.error(request, "حداقل یک عکس انتخاب کنید.")
        else:
            created = 0
            for uploaded in files[:12]:
                page = ImportPage.objects.create(image=uploaded)
                created += 1
                if not profile:
                    continue
                processed = process_page(page, profile)
                if processed.status == ImportPage.Status.ERROR:
                    messages.warning(request, f"پردازش {page}: {processed.error}")
            if profile:
                messages.success(
                    request,
                    f"{created} صفحه پردازش شد؛ همه ردیف‌ها در مرحله بازبینی هستند و هنوز ثبت نشده‌اند.",
                )
            else:
                messages.warning(
                    request,
                    f"{created} صفحه ذخیره شد، اما پروفایل هوش مصنوعی فعال نیست؛ بعد از تنظیم AI دکمه پردازش را بزنید.",
                )
            return redirect("ledger:import_list")
    return render(
        request,
        "ledger/import_upload.html",
        {"profile": AiProfile.objects.filter(active=True).first()},
    )


@require_POST
def import_process(request, pk: int):
    page = get_object_or_404(ImportPage, pk=pk)
    profile = AiProfile.objects.filter(active=True).first()
    processed = process_page(page, profile)
    if processed.status == ImportPage.Status.ERROR:
        messages.error(request, f"پردازش انجام نشد: {processed.error}")
    else:
        messages.success(request, "صفحه پردازش شد؛ ردیف‌ها فقط در مرحله بازبینی هستند و هنوز ثبت نشده‌اند.")
    return redirect("ledger:import_review", pk=page.pk)


def import_review(request, pk: int):
    page = get_object_or_404(ImportPage, pk=pk)
    rows = page.rows.all()
    row_forms = [(row, ImportRowForm(instance=row, prefix=f"r{row.pk}")) for row in rows]
    return render(
        request,
        "ledger/import_review.html",
        {
            "page": page,
            "row_forms": row_forms,
            "rows": rows,
            "counts": {
                "pending": rows.filter(status=ImportRow.Status.PENDING).count(),
                "approved": rows.filter(status=ImportRow.Status.APPROVED).count(),
                "committed": rows.filter(status=ImportRow.Status.COMMITTED).count(),
                "rejected": rows.filter(status=ImportRow.Status.REJECTED).count(),
            },
        },
    )


@require_POST
def import_row_update(request, pk: int, row_id: int):
    page = get_object_or_404(ImportPage, pk=pk)
    row = get_object_or_404(ImportRow, pk=row_id, page=page)
    action = request.POST.get("action")
    if action == "delete":
        row.delete()
        messages.success(request, "ردیف حذف شد.")
        return redirect("ledger:import_review", pk=page.pk)
    form = ImportRowForm(request.POST, instance=row, prefix=f"r{row.pk}")
    if form.is_valid():
        row = form.save(commit=False)
        # پس از ویرایش مبلغ/تاریخ، هشدار تکرار دوباره محاسبه می‌شود.
        row.duplicate_reason = sale_duplicate_warning(
            customer_id=row.customer_id,
            customer_name=row.customer_name,
            amount=row.amount,
            parsed_date=row.parsed_date,
            kind=row.kind,
        )
        if row.duplicate_reason and not row.duplicate_confirmed and action == "approve":
            form.add_error("duplicate_confirmed", "برای تأیید ردیف مشکوک به تکرار، تیک تأیید را بزنید.")
        else:
            row.status = (
                ImportRow.Status.APPROVED
                if action == "approve"
                else ImportRow.Status.REJECTED
                if action == "reject"
                else row.status
            )
            row.save()
            audit(
                "import_row",
                row.pk,
                action or "edit",
                source=AuditLog.Source.AI_IMPORT,
                after={"status": row.status, "amount": str(row.amount)},
            )
            messages.success(request, "ردیف ذخیره شد.")
            return redirect("ledger:import_review", pk=page.pk)
    rows = page.rows.all()
    row_forms = [(item, form if item.pk == row.pk else ImportRowForm(instance=item, prefix=f"r{item.pk}")) for item in rows]
    messages.error(request, "ردیف ذخیره نشد؛ خطاهای فرم را اصلاح کنید.")
    return render(
        request,
        "ledger/import_review.html",
        {
            "page": page,
            "rows": rows,
            "row_forms": row_forms,
            "counts": {
                "pending": rows.filter(status=ImportRow.Status.PENDING).count(),
                "approved": rows.filter(status=ImportRow.Status.APPROVED).count(),
                "committed": rows.filter(status=ImportRow.Status.COMMITTED).count(),
                "rejected": rows.filter(status=ImportRow.Status.REJECTED).count(),
            },
        },
    )


@require_POST
def import_commit(request, pk: int):
    page = get_object_or_404(ImportPage, pk=pk)
    action = request.POST.get("action")
    if action == "approve_all":
        allowed = page.rows.filter(status=ImportRow.Status.PENDING)
        if request.POST.get("confirm_duplicates") != "1":
            allowed = allowed.filter(duplicate_reason="")
        count = 0
        for row in allowed:
            row.status = ImportRow.Status.APPROVED
            if row.duplicate_reason:
                row.duplicate_confirmed = True
            row.save(update_fields=["status", "duplicate_confirmed", "updated_at"])
            audit("import_row", row.pk, "approve", source=AuditLog.Source.AI_IMPORT)
            count += 1
        messages.success(request, f"{count} ردیف تأیید شد؛ هنوز چیزی به دفتر اصلی اضافه نشده است.")
    elif action == "commit":
        committed, errors = commit_approved(page, page.rows.filter(status=ImportRow.Status.APPROVED))
        if committed:
            messages.success(request, f"{committed} ردیف تأییدشده به دفتر اصلی اضافه شد.")
        if errors:
            messages.error(request, "؛ ".join(errors[:5]))
        if not committed and not errors:
            messages.info(
                request,
                "ردیف تأییدشده‌ای برای ثبت وجود ندارد؛ ابتدا ردیف‌ها را تأیید کنید.",
            )
    return redirect("ledger:import_review", pk=page.pk)


@require_POST
def import_delete(request, pk: int):
    page = get_object_or_404(ImportPage, pk=pk)
    if request.POST.get("confirm") != "1":
        messages.error(request, "حذف صفحه نیاز به تأیید دارد.")
        return redirect("ledger:import_review", pk=page.pk)
    page.delete()
    messages.success(request, "صفحه و ردیف‌های بازبینی آن حذف شد.")
    return redirect("ledger:import_list")


_QUICK_KINDS = {"sale", "payment", "customer", "cheque"}


def _quick_money(value_text, currency, settings) -> tuple[str, str]:
    """خواندن مبلغ متن آزاد و تبدیل آن به واحد پول تنظیمات."""
    value, parsed_currency, reason = parse_amount_text(value_text)
    if value is None:
        return "", reason
    converted = _convert_preview_amount(value, parsed_currency or currency, settings.currency)
    return (str(converted) if converted is not None else ""), reason


def _quick_open_sale(customer, amount) -> tuple[object | None, int]:
    """اگر مشتری فقط یک فروش باز با مانده کافی داشته باشد، همان را برمی‌گرداند."""
    if customer is None:
        return None, 0
    open_sales = [
        sale
        for sale in Sale.objects.filter(customer=customer).exclude(status=Sale.Status.RETURNED)
        if sale.remaining_amount > 0
    ]
    if amount:
        candidates = [
            sale for sale in open_sales if sale.remaining_amount + Decimal("0.01") >= amount
        ]
    else:
        candidates = open_sales
    if len(candidates) == 1:
        return candidates[0], 1
    return None, len(candidates)


def _quick_other_preview(kind: str, data: dict, settings, parsed_date) -> dict:
    """پیش‌نمایش برای متن‌هایی که فروش نیستند: پرداخت، مشتری جدید یا چک."""
    amount_text = (
        data.get("amount_text")
        or data.get("total_amount_text")
        or data.get("payment_amount_text")
        or ""
    )
    amount, amount_reason = _quick_money(amount_text, data.get("currency"), settings)
    due_text = ""
    if kind == "cheque":
        due = parse_jalali_date(data.get("due_date_text")) or parsed_date
        due_text = format_jalali(due)
    preview = {
        "kind": kind,
        "customer_name": (data.get("customer_name") or "").strip(),
        "customer_phone": (data.get("customer_phone") or "").strip(),
        "address": (data.get("address") or "").strip(),
        "amount_text": amount_text,
        "amount": amount,
        "payment_method": data.get("payment_method") or "cash",
        "pos_name": data.get("pos_name") or "",
        "date_text": format_jalali(parsed_date),
        "time_text": data.get("time_text", ""),
        "cheque_number": (data.get("cheque_number") or "").strip(),
        "bank_name": (data.get("bank_name") or "").strip(),
        "due_date_text": due_text,
        "notes": data.get("notes", ""),
        "confidence": str(data.get("confidence", "")),
        "warnings": [],
        "raw": data,
    }
    if kind in {"payment", "cheque"} and not amount:
        preview["warnings"].append(
            "مبلغ خوانده نشد؛ آن را روشن‌تر بنویسید (مثلاً «۲ میلیون تومان»)."
        )
    if kind == "cheque" and not preview["cheque_number"]:
        preview["warnings"].append("شماره چک خوانده نشد؛ برای ثبت چک لازم است.")
    customer = (
        Customer.objects.filter(name__iexact=preview["customer_name"], is_deleted=False).first()
        if preview["customer_name"]
        else None
    )
    linked_sale, candidate_count = _quick_open_sale(
        customer, Decimal(amount) if amount else None
    )
    preview["linked_sale_id"] = linked_sale.pk if linked_sale else None
    preview["linked_sale_label"] = (
        f"فروش #{linked_sale.pk} — {linked_sale.product_name} — مانده {linked_sale.remaining_amount}"
        if linked_sale
        else ""
    )
    preview["open_sale_count"] = candidate_count
    if candidate_count > 1:
        preview["warnings"].append(
            "این مشتری چند فروش باز دارد؛ پرداخت بدون اتصال به فروش ثبت می‌شود و "
            "بعداً می‌توانید از صفحه پرداخت‌ها آن را به فروش دلخواه وصل کنید."
        )
    if kind in {"payment", "cheque"} and not preview["customer_name"]:
        preview["warnings"].append(
            "نام مشتری خوانده نشد؛ نام مشتری را در متن بنویسید. بدون نام مشتری "
            "پرداخت یا چک ثبت نمی‌شود."
        )
    if amount_reason:
        preview["warnings"].append(amount_reason)
    return preview


def _quick_preview(profile, text: str) -> dict:
    data = ai.parse_quick_entry(profile, text)
    settings = AppSettings.load()
    kind = str(data.get("kind") or "sale").strip().lower()
    if kind not in _QUICK_KINDS:
        kind = "sale"
    total, currency, total_reason = parse_amount_text(data.get("total_amount_text"))
    total = total if total is not None else parse_amount_text(data.get("total_amount"))[0]
    payment, payment_currency, payment_reason = parse_amount_text(
        data.get("payment_amount_text") or data.get("down_payment_text")
    )
    payment = payment if payment is not None else parse_amount_text(data.get("payment_amount"))[0]
    if payment_currency and currency and payment_currency != currency:
        payment = None
        payment_reason = "واحد مبلغ پرداخت با مبلغ کل یکسان نیست؛ نیازمند بررسی"
    parsed_date = parse_jalali_date(data.get("date_text")) or timezone.localdate()
    if kind != "sale":
        return _quick_other_preview(kind, data, settings, parsed_date)
    preview_items = []
    item_warnings = []
    raw_items = data.get("items") if isinstance(data.get("items"), list) else []
    for index, raw_item in enumerate(raw_items, start=1):
        if not isinstance(raw_item, dict):
            continue
        name = (raw_item.get("product_name") or "").strip()
        if not name:
            item_warnings.append(f"نام کالای ردیف {index} خوانده نشد.")
            continue
        unit_text = raw_item.get("unit_price_text") or raw_item.get("price_text") or ""
        unit_value, unit_currency, reason = parse_amount_text(unit_text)
        if unit_value is None:
            unit_value = parse_amount_text(raw_item.get("unit_price"))[0]
            unit_currency = None
        if reason:
            item_warnings.append(f"ردیف {index}: {reason}")
        unit_value = _convert_preview_amount(unit_value, unit_currency or currency, settings.currency)
        try:
            quantity = Decimal(str(raw_item.get("quantity") or "1"))
        except Exception:
            quantity = Decimal("1")
        discount, discount_currency, _discount_reason = parse_amount_text(
            raw_item.get("discount_text") or raw_item.get("discount_amount") or ""
        )
        discount = _convert_preview_amount(
            discount, discount_currency or currency, settings.currency
        ) or Decimal("0")
        gross = (unit_value or Decimal("0")) * quantity
        discount = min(max(discount, Decimal("0")), gross)
        preview_items.append(
            {
                "product_name": name,
                "model": (raw_item.get("model") or "").strip(),
                "quantity": str(quantity),
                "unit_price": str(unit_value or 0),
                "discount_amount": str(discount),
                "line_total": str(gross - discount),
                "notes": (raw_item.get("notes") or "").strip(),
            }
        )
    if preview_items:
        item_total = sum((Decimal(item["line_total"]) for item in preview_items), Decimal("0"))
        if total is None:
            total = item_total
        elif abs(total - item_total) > Decimal("1000"):
            item_warnings.append("جمع ردیف‌ها با مبلغ کل خوانده‌شده اختلاف دارد؛ بررسی کنید.")
    preview = {
        "kind": "sale",
        "customer_name": data.get("customer_name", ""),
        "seller_name": data.get("seller_name", ""),
        "is_self": bool(data.get("is_self")),
        "product_name": data.get("product_name") or (preview_items[0]["product_name"] if preview_items else ""),
        "model": data.get("model") or (preview_items[0]["model"] if preview_items else ""),
        "items": preview_items,
        "total_amount_text": data.get("total_amount_text") or data.get("total_amount") or "",
        "total_amount": str(_convert_preview_amount(total, currency, settings.currency)) if total else "",
        "payment_amount_text": data.get("payment_amount_text") or data.get("down_payment_text") or "",
        "payment_amount": str(_convert_preview_amount(payment, currency, settings.currency)) if payment else "",
        "payment_method": data.get("payment_method") or "cash",
        "pos_name": data.get("pos_name", ""),
        "date_text": format_jalali(parsed_date),
        "time_text": data.get("time_text", ""),
        "payment_type": data.get("payment_type") or ("installment" if data.get("installment_count") else "cash"),
        "installment_count": int(data.get("installment_count") or 0),
        "confidence": str(data.get("confidence", "")),
        "notes": data.get("notes", ""),
        "warnings": [item for item in (total_reason, payment_reason, *item_warnings) if item],
        "raw": data,
    }
    if total is not None and settings.currency == "toman" and total < 100000:
        preview["warnings"].append(
            "مبلغ استخراج‌شده برای یک فروش لوازم خانگی بسیار کوچک است؛ واحد تومان/ریال یا «میلیون» را بررسی کنید."
        )
    return preview


def _convert_preview_amount(value, source, target):
    if value is None:
        return None
    from .services import convert_currency

    return convert_currency(value, source or target, target)


@require_http_methods(["GET", "POST"])
def quick_entry(request):
    profile = AiProfile.objects.filter(active=True).first()
    form = QuickEntryForm(request.POST or None)
    preview = request.session.get("quick_preview")
    if request.method == "POST" and request.POST.get("action") == "confirm" and preview:
        try:
            kind = (preview.get("kind") or "sale").lower()
            if kind == "customer":
                return _confirm_quick_customer(request, preview)
            if kind in {"payment", "cheque"}:
                return _confirm_quick_money(request, preview)
            customer = Customer.objects.filter(name__iexact=preview["customer_name"]).first()
            if not customer:
                customer = Customer.objects.create(name=preview["customer_name"] or "مشتری ثبت سریع")
            seller = None
            if preview.get("seller_name"):
                seller = Seller.objects.filter(name__iexact=preview["seller_name"], active=True).first()
            if not seller:
                seller = (
                    Seller.objects.filter(is_self=True, active=True).first()
                    or Seller.objects.create(name=DEFAULT_OWNER_SELLER, is_self=True)
                )
            total = Decimal(preview.get("total_amount") or "0")
            down_payment = Decimal(preview.get("payment_amount") or "0")
            if total <= 0:
                raise LedgerError("مبلغ فروش مشخص نیست؛ ابتدا آن را در متن ذکر یا فرم را دستی پر کنید.")
            installment_count = int(preview.get("installment_count") or 0)
            payment_type = (
                preview.get("payment_type")
                if preview.get("payment_type") in Sale.PaymentType.values
                else Sale.PaymentType.CASH
            )
            pos = PosDevice.objects.filter(
                name__iexact=preview.get("pos_name") or "", active=True
            ).first()
            method = (
                preview.get("payment_method")
                if preview.get("payment_method") in Payment.Method.values
                else Payment.Method.CASH
            )
            sale = create_sale(
                {
                    "customer": customer,
                    "seller": seller,
                    "product_name": preview["product_name"] or "کالای ثبت سریع",
                    "model": preview.get("model", ""),
                    "items": preview.get("items") or [],
                    "total_amount": total,
                    "store_profit_percent": Decimal("0"),
                    "sale_datetime": timezone.make_aware(
                        datetime.combine(
                            parse_jalali_date(preview["date_text"]) or timezone.localdate(),
                            parse_time(preview.get("time_text")),
                        )
                    ),
                    "payment_type": payment_type,
                    "status": Sale.Status.ACTIVE,
                    "down_payment": down_payment
                    if payment_type == Sale.PaymentType.INSTALLMENT
                    else Decimal("0"),
                    "down_payment_method": method,
                    "down_payment_pos": pos,
                    "down_payment_pos_name": preview.get("pos_name", ""),
                    "installment_count": installment_count,
                    "notes": (preview.get("notes") or "") + " | ثبت سریع متنی با تأیید کاربر",
                }
            )
            if payment_type != Sale.PaymentType.INSTALLMENT and down_payment > 0:
                create_payment(
                    {
                        "customer": customer,
                        "sale": sale,
                        "amount": down_payment,
                        "paid_at": sale.sale_datetime,
                        "method": method,
                        "pos": pos,
                        "pos_name": preview.get("pos_name", ""),
                        "note": "ثبت سریع با تأیید کاربر",
                    },
                    confirm_overpay=True,
                )
            request.session.pop("quick_preview", None)
            messages.success(request, "ثبت سریع پس از تأیید شما در دفتر ذخیره شد.")
            return redirect("ledger:sale_detail", pk=sale.pk)
        except LedgerError as exc:
            messages.error(request, f"ثبت انجام نشد: {exc}")
    if request.method == "POST" and request.POST.get("action") != "confirm":
        if not profile:
            messages.error(request, "پروفایل هوش مصنوعی فعال نیست.")
        elif form.is_valid():
            try:
                preview = _quick_preview(profile, form.cleaned_data["text"])
                request.session["quick_preview"] = preview
                request.session["quick_text"] = form.cleaned_data["text"]
            except ai.AIError as exc:
                messages.error(request, str(exc))
    if request.POST.get("action") == "cancel":
        request.session.pop("quick_preview", None)
        request.session.pop("quick_text", None)
        preview = None
    return render(
        request,
        "ledger/quick_entry.html",
        {"form": form, "preview": preview, "profile": profile},
    )


def _quick_customer(preview: dict) -> Customer:
    """مشتری موجود را پیدا می‌کند یا در صورت نبود می‌سازد؛ بدون نام مشتری ثبت انجام نمی‌شود."""
    name = (preview.get("customer_name") or "").strip()
    if not name:
        raise LedgerError(
            "نام مشتری در متن مشخص نیست؛ نام مشتری را در متن بنویسید و دوباره پیش‌نمایش بگیرید."
        )
    customer = Customer.objects.filter(name__iexact=name, is_deleted=False).first()
    phone = (preview.get("customer_phone") or "").strip()
    if customer is None:
        return Customer.objects.create(
            name=name,
            phone=phone,
            address=(preview.get("address") or "").strip(),
            note=(preview.get("notes") or "").strip(),
        )
    if phone and not customer.phone:
        customer.phone = phone
        customer.save(update_fields=["phone", "updated_at"])
    return customer


def _quick_moment(preview: dict):
    day = parse_jalali_date(preview.get("date_text")) or timezone.localdate()
    return timezone.make_aware(datetime.combine(day, parse_time(preview.get("time_text"))))


def _confirm_quick_customer(request, preview: dict):
    name = (preview.get("customer_name") or "").strip()
    if not name:
        raise LedgerError("نام مشتری در متن مشخص نیست.")
    existing = Customer.objects.filter(name__iexact=name, is_deleted=False).first()
    if existing is not None:
        raise LedgerError(f"مشتری «{existing.name}» از قبل ثبت شده است؛ نیازی به ثبت دوباره نیست.")
    customer = Customer.objects.create(
        name=name,
        phone=(preview.get("customer_phone") or "").strip(),
        address=(preview.get("address") or "").strip(),
        note=(preview.get("notes") or "").strip(),
    )
    request.session.pop("quick_preview", None)
    request.session.pop("quick_text", None)
    messages.success(request, "مشتری جدید پس از تأیید شما ثبت شد.")
    return redirect("ledger:customer_detail", pk=customer.pk)


def _confirm_quick_money(request, preview: dict):
    """ثبت پرداخت/دریافت یا چک دریافتی از روی پیش‌نمایش تأییدشده."""
    kind = preview.get("kind")
    amount = Decimal(preview.get("amount") or "0")
    if amount <= 0:
        raise LedgerError("مبلغ در متن مشخص نیست؛ ابتدا مبلغ را روشن بنویسید.")
    customer = _quick_customer(preview)
    sale = None
    if preview.get("linked_sale_id"):
        sale = (
            Sale.objects.filter(pk=preview["linked_sale_id"], customer=customer)
            .exclude(status=Sale.Status.RETURNED)
            .first()
        )
    method = (
        preview.get("payment_method")
        if preview.get("payment_method") in Payment.Method.values
        else Payment.Method.CASH
    )
    pos = PosDevice.objects.filter(
        name__iexact=preview.get("pos_name") or "", active=True
    ).first()
    note = (preview.get("notes") or "").strip() + " | ثبت سریع متنی با تأیید کاربر"
    if kind == "cheque":
        number = (preview.get("cheque_number") or "").strip()
        if not number:
            raise LedgerError("شماره چک در متن مشخص نیست؛ آن را در متن بنویسید.")
        due_date = parse_jalali_date(preview.get("due_date_text")) or timezone.localdate()
        create_cheque(
            {
                "customer": customer,
                "sale": sale,
                "amount": amount,
                "number": number,
                "bank_name": (preview.get("bank_name") or "").strip(),
                "due_date": due_date,
                "pos": pos,
                "pos_name": preview.get("pos_name", ""),
                "note": note,
            }
        )
        request.session.pop("quick_preview", None)
        request.session.pop("quick_text", None)
        messages.success(request, "چک دریافتی پس از تأیید شما ثبت شد.")
        return redirect("ledger:cheque_list")
    create_payment(
        {
            "customer": customer,
            "sale": sale,
            "amount": amount,
            "paid_at": _quick_moment(preview),
            "method": method,
            "pos": pos,
            "pos_name": preview.get("pos_name", ""),
            "note": note,
        },
        confirm_overpay=True,
    )
    request.session.pop("quick_preview", None)
    request.session.pop("quick_text", None)
    messages.success(request, "پرداخت/دریافت پس از تأیید شما ثبت شد.")
    return redirect("ledger:payment_list")


@require_POST
def voice_transcribe(request):
    """تبدیل صدای ضبط‌شده به متن؛ نتیجه فقط برای پیش‌نمایش برمی‌گردد و خودکار ثبت نمی‌شود."""
    profile = AiProfile.objects.filter(active=True).first()
    if not profile:
        return JsonResponse(
            {"ok": False, "error": "پروفایل هوش مصنوعی فعالی وجود ندارد. ابتدا تنظیمات AI را کامل کنید."},
            status=400,
        )
    audio = request.FILES.get("audio")
    if not audio:
        return JsonResponse({"ok": False, "error": "فایل صدا دریافت نشد."}, status=400)
    try:
        text = ai.transcribe_audio(profile, audio)
    except ai.AIError as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=400)
    return JsonResponse({"ok": True, "text": text})


def audit_log(request):
    qs = AuditLog.objects.all()
    entity = request.GET.get("entity")
    if entity:
        qs = qs.filter(entity=entity)
    source = request.GET.get("source")
    if source:
        qs = qs.filter(source=source)
    page_obj = _paginate(request, qs, 50)
    return render(
        request,
        "ledger/audit_log.html",
        {"page_obj": page_obj, "logs": page_obj.object_list, "entity": entity or "", "source": source or ""},
    )


def backup_page(request):
    return render(
        request,
        "ledger/backup.html",
        {
            "form": BackupRestoreForm(),
            "backups": list_backups(),
            "status": backup_status(),
        },
    )


@require_POST
def backup_manual(request):
    try:
        info = create_backup("manual")
        messages.success(
            request,
            f"پشتیبان دستی ساخته و سالم بررسی شد: {info['name']}",
        )
    except Exception as exc:
        messages.error(request, f"پشتیبان ساخته نشد: {exc}")
    return redirect("ledger:backup")


def backup_download(request):
    include_key = request.GET.get("include_key") == "1"
    payload = build_backup(include_ai_key=include_key)
    filename = f"hesabdar-backup-{timezone.localdate():%Y-%m-%d}.zip"
    return _deliver_file(request, payload, filename, "application/zip")


def backup_download_saved(request, name: str):
    backup_root = (Path(django_settings.DATA_DIR) / "backups").resolve()
    target = (backup_root / name).resolve()
    if target.parent != backup_root or not target.name.startswith("hesabdar-backup-"):
        messages.error(request, "فایل پشتیبان معتبر نیست.")
        return redirect("ledger:backup")
    if not target.is_file():
        messages.error(request, "فایل پشتیبان پیدا نشد.")
        return redirect("ledger:backup")
    return _deliver_file(request, target.read_bytes(), target.name, "application/zip")


@require_POST
def backup_restore(request):
    form = BackupRestoreForm(request.POST, request.FILES)
    if not form.is_valid():
        return render(
            request,
            "ledger/backup.html",
            {
                "form": form,
                "backups": list_backups(),
                "status": backup_status(),
            },
        )
    try:
        token, summary = save_pending_restore(form.cleaned_data["archive"])
        request.session["backup_restore_token"] = token
        return render(
            request,
            "ledger/backup_restore_confirm.html",
            {"token": token, "summary": summary, "filename": form.cleaned_data["archive"].name},
        )
    except Exception as exc:
        messages.error(request, f"فایل پشتیبان پذیرفته نشد: {exc}")
        return redirect("ledger:backup")


@require_POST
def backup_restore_apply(request):
    token = request.POST.get("token") or ""
    if not token or token != request.session.get("backup_restore_token"):
        messages.error(request, "تأیید بازیابی معتبر نیست. لطفاً فایل را دوباره بارگذاری کنید.")
        return redirect("ledger:backup")
    try:
        result = apply_pending_restore(token)
        request.session.pop("backup_restore_token", None)
        applied = result.get("migrations") or []
        detail = f" مهاجرت اجراشده: {'، '.join(applied)}." if applied else ""
        messages.success(
            request,
            f"بازیابی انجام شد. پشتیبان ایمنی قبل از بازیابی: {result['safety_backup']['name']}.{detail}",
        )
        if result.get("migration_error"):
            messages.warning(
                request,
                "بازیابی انجام شد، اما اجرای خودکار مهاجرت‌ها خطا داد: "
                + result["migration_error"]
                + " از چت عیب‌یاب، ابزار «اجرای مهاجرت‌های جامانده» را اجرا کنید.",
            )
    except Exception as exc:
        messages.error(request, f"بازیابی انجام نشد: {exc}")
    return redirect("ledger:backup")


@require_POST
def backup_restore_cancel(request):
    token = request.POST.get("token") or request.session.get("backup_restore_token")
    clear_pending_restore(token)
    request.session.pop("backup_restore_token", None)
    messages.info(request, "بازیابی لغو شد.")
    return redirect("ledger:backup")
