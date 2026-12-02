"""هشدارهای قانون‌محور (بدون هوش مصنوعی) برای فروش و پرداخت.

هشدارها فقط اطلاع می‌دهند و جلوی ثبت را نمی‌گیرند؛ کاربر می‌تواند بگوید «درست است».
"""

from __future__ import annotations

import statistics
from datetime import timedelta
from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone

from .models import Payment, Sale
from .services import money

CENT = Decimal("0.01")
OUTLIER_FACTOR = Decimal("10")
FUTURE_TOLERANCE = timedelta(minutes=10)


def _previous_sales(product_name: str, model: str, exclude_sale_id=None):
    query = (
        Sale.objects.filter(product_name__iexact=product_name.strip())
        .exclude(status=Sale.Status.RETURNED)
        .exclude(total_amount__lte=0)
        .order_by("-sale_datetime")
    )
    if model.strip():
        query = query.filter(model__iexact=model.strip())
    if exclude_sale_id:
        query = query.exclude(pk=exclude_sale_id)
    return query[:30]


def price_reference(product_name: str, model: str = "", exclude_sale_id=None) -> dict | None:
    """میانه قیمت‌های قبلی همان کالا و همان مدل."""
    amounts = [money(sale.total_amount) for sale in _previous_sales(product_name, model, exclude_sale_id)]
    if len(amounts) < 2:
        return None
    median = money(statistics.median([float(value) for value in amounts]))
    if median <= 0:
        return None
    return {"median": median, "count": len(amounts)}


def sale_warnings(data: dict, *, exclude_sale_id=None) -> list[dict]:
    warnings: list[dict] = []
    when = data.get("sale_datetime")
    if when and when > timezone.now() + FUTURE_TOLERANCE:
        warnings.append(
            {
                "code": "future_date",
                "message": "تاریخ و ساعت این فروش در آینده است.",
            }
        )
    total = money(data.get("total_amount"))
    product_name = (data.get("product_name") or "").strip()
    model = (data.get("model") or "").strip()
    if product_name and total > 0:
        reference = price_reference(product_name, model, exclude_sale_id)
        if reference:
            median = reference["median"]
            if total >= median * OUTLIER_FACTOR:
                warnings.append(
                    {
                        "code": "price_high",
                        "message": (
                            f"مبلغ این فروش {total:,.0f} است، در حالی که میانه قیمت قبلی همین کالا "
                            f"{median:,.0f} بوده ({reference['count']} فروش). ممکن است یک صفر اضافه وارد شده باشد."
                        ),
                    }
                )
            elif total <= median / OUTLIER_FACTOR:
                warnings.append(
                    {
                        "code": "price_low",
                        "message": (
                            f"مبلغ این فروش {total:,.0f} است، در حالی که میانه قیمت قبلی همین کالا "
                            f"{median:,.0f} بوده. یک صفر کم نشده باشد؟"
                        ),
                    }
                )
    return warnings


def payment_warnings(data: dict, *, exclude_payment_id=None) -> list[dict]:
    warnings: list[dict] = []
    amount = money(data.get("amount"))
    paid_at = data.get("paid_at")
    sale = data.get("sale")
    if paid_at and paid_at > timezone.now() + FUTURE_TOLERANCE:
        warnings.append(
            {"code": "future_date", "message": "تاریخ و ساعت این پرداخت در آینده است."}
        )
    if sale is not None and amount > 0:
        remaining = sale.remaining_amount
        if amount > remaining + CENT:
            warnings.append(
                {
                    "code": "overpay",
                    "message": (
                        f"مبلغ پرداخت {amount:,.0f} از مانده بدهی این فروش ({remaining:,.0f}) بیشتر است."
                    ),
                }
            )
    customer = data.get("customer")
    method = data.get("method")
    if customer and paid_at and amount > 0:
        start = paid_at - timedelta(minutes=5)
        end = paid_at + timedelta(minutes=5)
        query = Payment.objects.filter(
            customer=customer,
            amount=amount,
            paid_at__range=(start, end),
            is_void=False,
        )
        if exclude_payment_id:
            query = query.exclude(pk=exclude_payment_id)
        if query.exists():
            warnings.append(
                {
                    "code": "duplicate_payment",
                    "message": "پرداخت هم‌مبلغ برای همین مشتری در فاصله چند دقیقه ثبت شده است؛ ممکن است تکراری باشد.",
                }
            )
    return warnings


def unpaid_installment_total(sale) -> Decimal:
    value = sale.installments.aggregate(total=Sum("amount"))["total"] or Decimal("0")
    return money(value)
