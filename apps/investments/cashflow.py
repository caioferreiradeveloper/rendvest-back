from datetime import datetime, time

from django.utils import timezone
from django.utils.text import slugify

from apps.transactions.models import Transaction
from core.enums import Bank, Type


def record_investment_movement(*, user, kind, amount, date, category, description, bank=""):
    bank_code = Bank.NOT_INFORMED
    if bank:
        bank_code = next(
            (code for code, label in Bank.choices
             if slugify(bank) in (slugify(code), slugify(label))),
            Bank.OTHER,
        )
    return Transaction.objects.create(
        user=user,
        type=kind,
        amount=amount,
        occurred_at=timezone.make_aware(datetime.combine(date, time.min)),
        category=category,
        description=description,
        bank=bank_code,
        investment_generated=True,
    )


def record_purchase(serializer, *, user, category):
    values = serializer.validated_data
    movement = record_investment_movement(
        user=user,
        kind=Type.EXPENSE,
        amount=values["amount"],
        date=values["invested_at"],
        category=category,
        description=values["asset"],
        bank=values.get("bank", ""),
    )
    return serializer.save(user=user, purchase_transaction=movement)
