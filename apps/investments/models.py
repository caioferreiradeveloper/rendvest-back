from django.conf import settings
from django.db import models


class MarketSnapshot(models.Model):
    endpoint = models.CharField(max_length=120, primary_key=True)
    data = models.JSONField(null=True)
    fetched_at = models.DateTimeField(null=True)


class RealEstateFund(models.Model):
    ticker = models.CharField(max_length=6, primary_key=True)
    data = models.JSONField(default=dict)
    updated_at = models.DateTimeField(null=True, db_index=True)


class Investment(models.Model):
    class Type(models.TextChoices):
        STOCK = "stock", "Ação"
        FII = "fii", "FII"
        TREASURY = "treasury", "Tesouro Direto"
        FIXED = "fixed", "Renda fixa"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    type = models.CharField(max_length=8, choices=Type.choices)
    asset = models.CharField(max_length=120)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    invested_at = models.DateField()
    maturity_date = models.DateField(null=True, blank=True)
    quantity = models.PositiveIntegerField(null=True, blank=True)
    bank = models.CharField(max_length=120, blank=True)
    product = models.CharField(max_length=32, blank=True)
    indexer = models.CharField(max_length=12, blank=True)
    rate = models.DecimalField(max_digits=8, decimal_places=4, null=True, blank=True)
    reference_rate = models.DecimalField(max_digits=8, decimal_places=4, null=True, blank=True)
    purchase_transaction = models.OneToOneField(
        "transactions.Transaction", on_delete=models.SET_NULL, null=True, editable=False
    )

    class Meta:
        ordering = ("-invested_at", "-pk")
        constraints = [
            models.CheckConstraint(
                condition=models.Q(quantity__isnull=True) | models.Q(quantity__gt=0, type="fii"),
                name="investment_fii_quantity_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(amount__gt=0) | models.Q(amount=0, type__in=("fixed", "treasury")),
                name="investment_amount_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        type="treasury",
                        maturity_date__isnull=False,
                        maturity_date__gte=models.F("invested_at"),
                    )
                    | models.Q(type="fixed", maturity_date__gte=models.F("invested_at"))
                    | (~models.Q(type="treasury") & models.Q(maturity_date__isnull=True))
                ),
                name="investment_maturity_valid",
            ),
        ]


class FixedIncomeEntry(models.Model):
    class Kind(models.TextChoices):
        RETURN = "return", "Rendimento diário"
        MONTHLY = "monthly", "Rendimento mensal"
        PRINCIPAL = "principal", "Atualização do valor aplicado"
        WITHDRAW_PRINCIPAL = "out_base", "Retirada do valor aplicado"
        WITHDRAW_YIELD = "out_yield", "Retirada de rendimento"
        WITHDRAW_TOTAL = "out_total", "Retirada de renda fixa"

    investment = models.ForeignKey(
        Investment, on_delete=models.CASCADE, related_name="fixed_income_entries"
    )
    kind = models.CharField(max_length=9, choices=Kind.choices)
    date = models.DateField()
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    request_id = models.UUIDField(null=True, editable=False)
    withdrawn_yield_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)

    class Meta:
        ordering = ("-date", "-pk")
        constraints = [
            models.UniqueConstraint(
                fields=("investment", "kind", "date"),
                condition=models.Q(kind__in=("return", "monthly", "principal")),
                name="fixed_income_entry_per_day",
            ),
            models.UniqueConstraint(
                fields=("investment", "request_id"), name="fixed_income_request_per_investment"
            ),
        ]


class FundIncome(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    ticker = models.CharField(max_length=6)
    month = models.DateField()
    amount = models.DecimalField(max_digits=14, decimal_places=2)

    class Meta:
        ordering = ("-month",)
        constraints = [
            models.UniqueConstraint(fields=("user", "ticker", "month"), name="fund_income_per_month"),
            models.CheckConstraint(condition=models.Q(amount__gt=0), name="fund_income_positive"),
        ]
