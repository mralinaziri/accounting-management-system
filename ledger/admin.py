from django.contrib import admin

from .models import (
    AiProfile,
    AppSettings,
    AuditLog,
    Cheque,
    CommissionSettlement,
    Customer,
    ImportPage,
    ImportRow,
    Installment,
    InstallmentAllocation,
    InstallmentFollowUp,
    MyInstallment,
    Payment,
    PosDevice,
    Product,
    Sale,
    SaleItem,
    Seller,
)


@admin.register(Sale)
class SaleAdmin(admin.ModelAdmin):
    list_display = ("id", "customer", "product_name", "total_amount", "status", "sale_datetime")
    list_filter = ("status", "payment_type", "seller_is_self")
    search_fields = ("customer__name", "product_name", "model")


@admin.register(SaleItem)
class SaleItemAdmin(admin.ModelAdmin):
    list_display = ("id", "sale", "position", "product_name", "quantity", "unit_price")
    search_fields = ("product_name", "model", "sale__customer__name")


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ("id", "customer", "amount", "method", "paid_at", "is_void")
    list_filter = ("method", "is_void")


@admin.register(Installment)
class InstallmentAdmin(admin.ModelAdmin):
    list_display = ("id", "sale", "number", "due_date", "amount")


@admin.register(InstallmentFollowUp)
class InstallmentFollowUpAdmin(admin.ModelAdmin):
    list_display = ("id", "installment", "followed_at", "result", "promise_date")
    list_filter = ("result",)


@admin.register(Cheque)
class ChequeAdmin(admin.ModelAdmin):
    list_display = ("id", "customer", "number", "bank_name", "amount", "due_date", "status")
    list_filter = ("status",)


@admin.register(MyInstallment)
class MyInstallmentAdmin(admin.ModelAdmin):
    list_display = ("id", "title", "creditor", "amount", "due_date", "status")
    list_filter = ("status",)


admin.site.register(
    [
        AppSettings,
        Seller,
        Customer,
        Product,
        PosDevice,
        InstallmentAllocation,
        CommissionSettlement,
        AiProfile,
        ImportPage,
        ImportRow,
        AuditLog,
    ]
)
