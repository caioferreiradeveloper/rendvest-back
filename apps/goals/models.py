import uuid
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models


class Goal(models.Model):
    class Type(models.TextChoices):
        PURCHASE = "purchase", "Compra planejada"
        SAVINGS = "savings", "Dinheiro guardado"
        EMERGENCY = "emergency", "Reserva de emergência"
        INVESTED = "invested", "Total investido"
        DIVIDENDS = "dividends", "Dividendos no mês"
        STOCKS = "stocks", "Ações"
        FIIS = "fiis", "Fundos imobiliários"
        FIXED_INCOME = "fixedIncome", "Renda fixa"
        OTHER = "other", "Outro objetivo"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="goals"
    )
    public_id = models.UUIDField(default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=100)
    type = models.CharField(max_length=12, choices=Type.choices)
    target = models.DecimalField(
        max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))]
    )
    manual_amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    deadline = models.DateField(null=True, blank=True)
    budget = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "public_id"], name="goals_user_public_id_unique"
            ),
            models.CheckConstraint(condition=models.Q(target__gt=0), name="goals_target_positive"),
            models.CheckConstraint(
                condition=models.Q(manual_amount__gte=0), name="goals_amount_nonnegative"
            ),
            models.CheckConstraint(
                condition=models.Q(budget__isnull=True) | models.Q(budget__gte=0),
                name="goals_budget_nonnegative",
            ),
        ]


class GoalPlanSnapshot(models.Model):
    goal = models.OneToOneField(Goal, on_delete=models.CASCADE, related_name="plan_snapshot")
    assumptions = models.JSONField()
    plan = models.JSONField()
    saved_at = models.DateTimeField(auto_now=True)
