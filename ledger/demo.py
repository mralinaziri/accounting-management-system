"""داده نمونه و پاک‌سازی آن — مشترک بین دستور مدیریتی و رابط کاربری.

همه رکوردها با برچسب «آزمایشی» ساخته می‌شوند تا حذفشان ایمن باشد.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone

from .jalali import add_jalali_months
from .models import (
    AppSettings,
    CommissionSettlement,
    Customer,
    Payment,
    PosDevice,
    Product,
    Sale,
    Seller,
)
from .services import create_payment, create_sale

DEMO_LABEL = "آزمایشی"


def purge_demo_data() -> dict:
    """حذف فقط رکوردهای آزمایشی؛ داده واقعی دست‌نخورده می‌ماند."""
    customer_ids = list(
        Customer.objects.filter(note__contains=DEMO_LABEL).values_list("pk", flat=True)
    )
    sale_ids = list(
        Sale.objects.filter(customer_id__in=customer_ids).values_list("pk", flat=True)
    )
    payments = Payment.objects.filter(
        Q(customer_id__in=customer_ids) | Q(sale_id__in=sale_ids)
    )
    payment_count = payments.count()
    payments.delete()
    sale_count = Sale.objects.filter(pk__in=sale_ids).count()
    Sale.objects.filter(pk__in=sale_ids).delete()
    CommissionSettlement.objects.filter(note__contains=DEMO_LABEL).delete()
    customers = Customer.objects.filter(pk__in=customer_ids).count()
    Customer.objects.filter(pk__in=customer_ids).delete()
    Product.objects.filter(note__contains=DEMO_LABEL).delete()
    Seller.objects.filter(name__contains=DEMO_LABEL).delete()
    PosDevice.objects.filter(name__contains=DEMO_LABEL).delete()
    return {
        "customers": customers,
        "sales": sale_count,
        "payments": payment_count,
    }


def create_demo_data() -> dict:
    """ساخت داده نمونه با نام و توضیح «آزمایشی»."""
    purge_demo_data()
    AppSettings.load()

    self_seller, _ = Seller.objects.get_or_create(
        name="خودم", defaults={"is_self": True, "active": True}
    )
    other_seller = Seller.objects.create(name=f"همکار رضا ({DEMO_LABEL})", is_self=False)
    pos_melat = PosDevice.objects.create(name=f"پوز ملت ({DEMO_LABEL})")
    pos_refah = PosDevice.objects.create(name=f"پوز رفاه ({DEMO_LABEL})")

    fridge = Product.objects.create(
        name="یخچال ساید پاکشوما",
        brand="پاکشوما",
        model="SBS-660",
        category="یخچال",
        default_price=Decimal("42000000"),
        note=DEMO_LABEL,
    )
    washer = Product.objects.create(
        name="لباسشویی سامسونگ",
        brand="سامسونگ",
        model="WW80",
        category="لباسشویی",
        default_price=Decimal("28000000"),
        note=DEMO_LABEL,
    )
    tv = Product.objects.create(
        name="تلویزیون ایکس‌ویژن",
        brand="ایکس‌ویژن",
        model="43A",
        category="صوتی و تصویری",
        default_price=Decimal("15000000"),
        note=DEMO_LABEL,
    )

    customer_1 = Customer.objects.create(
        name=f"خانم احمدی ({DEMO_LABEL})", phone="09120000001", note=DEMO_LABEL
    )
    customer_2 = Customer.objects.create(
        name=f"آقای رضایی ({DEMO_LABEL})", phone="09120000002", note=DEMO_LABEL
    )
    customer_3 = Customer.objects.create(
        name=f"خانم کریمی ({DEMO_LABEL})", phone="09120000003", note=DEMO_LABEL
    )

    today = timezone.localdate()

    def at(days_ago: int, hour: int = 12) -> datetime:
        return timezone.make_aware(
            datetime.combine(today - timedelta(days=days_ago), time(hour, 30))
        )

    sale_1 = create_sale(
        {
            "customer": customer_1,
            "seller": self_seller,
            "product": fridge,
            "product_name": fridge.name,
            "model": fridge.model,
            "total_amount": Decimal("28000000"),
            "store_profit_percent": Decimal("14"),
            "sale_datetime": at(2, 17),
            "payment_type": Sale.PaymentType.CASH,
            "status": Sale.Status.ACTIVE,
            "down_payment": Decimal("0"),
            "notes": f"{DEMO_LABEL} — نمونه فروش نقدی خودم",
        }
    )
    create_payment(
        {
            "customer": customer_1,
            "sale": sale_1,
            "amount": Decimal("28000000"),
            "paid_at": at(2, 17),
            "method": Payment.Method.POS,
            "pos": pos_melat,
            "pos_name": pos_melat.name,
            "reference": "123456",
            "note": f"{DEMO_LABEL} — تسویه کامل با پوز",
        },
        confirm_overpay=True,
    )

    sale_2 = create_sale(
        {
            "customer": customer_2,
            "seller": other_seller,
            "product": tv,
            "product_name": tv.name,
            "model": tv.model,
            "total_amount": Decimal("15000000"),
            "store_profit_percent": Decimal("9"),
            "sale_datetime": at(1, 11),
            "payment_type": Sale.PaymentType.CASH,
            "status": Sale.Status.ACTIVE,
            "down_payment": Decimal("0"),
            "notes": f"{DEMO_LABEL} — نمونه فروش همکار با پرداخت ناقص",
        }
    )
    create_payment(
        {
            "customer": customer_2,
            "sale": sale_2,
            "amount": Decimal("10000000"),
            "paid_at": at(1, 12),
            "method": Payment.Method.POS,
            "pos": pos_refah,
            "pos_name": pos_refah.name,
            "reference": "778899",
            "note": f"{DEMO_LABEL} — پرداخت علی‌الحساب",
        }
    )

    sale_3 = create_sale(
        {
            "customer": customer_3,
            "seller": self_seller,
            "product": fridge,
            "product_name": fridge.name,
            "model": fridge.model,
            "total_amount": Decimal("42000000"),
            "store_profit_percent": Decimal("15"),
            "sale_datetime": at(70, 16),
            "payment_type": Sale.PaymentType.INSTALLMENT,
            "status": Sale.Status.ACTIVE,
            "down_payment": Decimal("10000000"),
            "down_payment_method": Payment.Method.POS,
            "down_payment_pos": pos_melat,
            "down_payment_pos_name": pos_melat.name,
            "installment_count": 4,
            "first_due_date": add_jalali_months(today, -2),
            "notes": f"{DEMO_LABEL} — فروش اقساطی با دو قسط سررسیدگذشته",
        }
    )
    first_installment = sale_3.installments.order_by("number").first()
    create_payment(
        {
            "customer": customer_3,
            "sale": sale_3,
            "amount": Decimal("3000000"),
            "paid_at": at(20, 18),
            "method": Payment.Method.POS,
            "pos": pos_refah,
            "pos_name": pos_refah.name,
            "note": f"{DEMO_LABEL} — پرداخت جزئی قسط اول",
        },
        manual_allocations={first_installment.pk: Decimal("3000000")},
    )

    create_sale(
        {
            "customer": customer_1,
            "seller": other_seller,
            "product": washer,
            "product_name": washer.name,
            "model": washer.model,
            "total_amount": Decimal("24000000"),
            "store_profit_percent": Decimal("11"),
            "sale_datetime": at(5, 13),
            "payment_type": Sale.PaymentType.INSTALLMENT,
            "status": Sale.Status.ACTIVE,
            "down_payment": Decimal("4000000"),
            "installment_count": 5,
            "first_due_date": add_jalali_months(today, 1),
            "notes": f"{DEMO_LABEL} — فروش اقساطی همکار",
        }
    )

    create_payment(
        {
            "customer": customer_2,
            "sale": None,
            "amount": Decimal("2000000"),
            "paid_at": at(0, 10),
            "method": Payment.Method.CARD_TO_CARD,
            "pos_name": "کارت به کارت",
            "reference": "445566",
            "note": f"{DEMO_LABEL} — پرداخت مرتبط‌نشده برای تست هشدار",
        }
    )

    CommissionSettlement.objects.create(
        amount=Decimal("500000"),
        settled_at=at(3, 19),
        reference="SETTLE-DEMO",
        note=f"{DEMO_LABEL} — نمونه دریافت پورسانت از فروشگاه",
    )

    return {
        "sales": Sale.objects.count(),
        "payments": Payment.objects.count(),
    }
