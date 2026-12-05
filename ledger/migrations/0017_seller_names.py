"""یکسان‌سازی نام فروشنده‌ها با نام‌های پیش‌فرض خنثی."""

from django.db import migrations

SELLERS = (
    ("همکار", False),
    ("فروشندهٔ من", True),
)

RENAMES = {"خودم": "فروشندهٔ من", "جمعه": "فروشندهٔ من", "همکار": "همکار"}


def forwards(apps, schema_editor):
    Seller = apps.get_model("ledger", "Seller")
    existing = {seller.name: seller for seller in Seller.objects.all()}

    for old_name, new_name in RENAMES.items():
        seller = existing.get(old_name)
        if seller is None or old_name == new_name:
            continue
        duplicate = Seller.objects.filter(name=new_name).exclude(pk=seller.pk).first()
        if duplicate is not None:
            seller.active = False
            seller.is_self = False
            seller.save(update_fields=["active", "is_self"])
        else:
            seller.name = new_name
            seller.is_self = new_name == "فروشندهٔ من"
            seller.active = True
            seller.save(update_fields=["name", "is_self", "active"])
            existing.pop(old_name, None)
            existing[new_name] = seller

    for name, is_self in SELLERS:
        seller = existing.get(name)
        if seller is None:
            Seller.objects.create(name=name, is_self=is_self)
            continue
        changed = []
        if seller.is_self != is_self:
            seller.is_self = is_self
            changed.append("is_self")
        if not seller.active:
            seller.active = True
            changed.append("active")
        if changed:
            seller.save(update_fields=changed)


class Migration(migrations.Migration):
    dependencies = [("ledger", "0016_rename_trust_account")]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
