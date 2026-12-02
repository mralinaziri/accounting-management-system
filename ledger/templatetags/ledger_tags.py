from decimal import Decimal

from django import template

from ledger.jalali import format_jalali, format_time
from ledger.models import Sale
from ledger.number_words import money_to_words

register = template.Library()


@register.filter
def toman(value):
    try:
        value = Decimal(str(value or 0))
        if value == value.to_integral_value():
            return f"{value:,.0f}"
        return f"{value:,.2f}"
    except Exception:
        return value


@register.filter
def percent(value):
    try:
        return f"{Decimal(str(value)):g}٪"
    except Exception:
        return value


@register.filter
def jalali(value):
    return format_jalali(value)


@register.filter
def jalali_datetime(value):
    return format_jalali(value, "datetime")


@register.filter
def jalali_long(value):
    return format_jalali(value, "long")


@register.filter
def money_words(value):
    return money_to_words(value)


@register.filter
def clock(value):
    return format_time(value)


@register.filter
def status_badge(value):
    mapping = {
        Sale.Status.ACTIVE: "badge-ok",
        Sale.Status.CORRECTED: "badge-warn",
        Sale.Status.RETURNED: "badge-danger",
        "paid": "badge-ok",
        "overdue": "badge-danger",
        "partial": "badge-warn",
        "pending": "badge",
    }
    return mapping.get(value, "badge")


@register.filter
def attr(value, name):
    return getattr(value, name, "")


@register.simple_tag(takes_context=True)
def querystring(context, **kwargs):
    query = context["request"].GET.copy()
    for key, value in kwargs.items():
        query[key] = value
    return query.urlencode()
