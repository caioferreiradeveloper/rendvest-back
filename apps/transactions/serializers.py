# Django imports
from django.utils import timezone
from rest_framework import serializers

# App imports
from apps.monthlies.invoices import InvoiceField, invoice_months_for, validate_open_invoice
from apps.monthlies.models import Monthly
from apps.transactions.models import Transaction
from core.enums import Type


# Serializer responsible for validating new user transactions
class TransactionSerializer(serializers.ModelSerializer):
    invoice = InvoiceField(required=False, allow_null=True)
    invoice_month = serializers.DateField(
        format="%Y-%m", input_formats=["%Y-%m"], required=False, allow_null=True
    )

    class Meta:
        model = Transaction
        fields = [
            "id",
            "type",
            "amount",
            "bank",
            "category",
            "description",
            "occurred_at",
            "invoice",
            "invoice_month",
            "investment_generated",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at", "investment_generated"]

    # Ensures the transaction amount is positive
    def validate_amount(self, value):
        if value <= 0:
            raise serializers.ValidationError("O valor deve ser maior que zero.")
        return value

    def validate(self, attrs):
        instance = self.instance
        if instance and instance.investment_generated:
            raise serializers.ValidationError("Este lançamento foi gerado pelos investimentos.")
        if instance and instance.monthly_settlement_id:
            raise serializers.ValidationError(
                "Este lançamento foi gerado pela baixa da mensalidade."
            )

        old_invoice_id = getattr(instance, "invoice_id", None)
        invoice_id = old_invoice_id
        if "invoice" in attrs:
            invoice_id = attrs["invoice"].pk if attrs["invoice"] else None

        month = attrs.get("invoice_month")
        if invoice_id is None and month:
            raise serializers.ValidationError({"invoice_month": "Selecione uma fatura."})
        if not (old_invoice_id or invoice_id):
            return attrs

        invoices = {
            invoice.pk: invoice
            for invoice in Monthly.objects.filter(
                pk__in={pk for pk in (old_invoice_id, invoice_id) if pk is not None},
                user=self.context["request"].user,
                is_invoice=True,
            )
            .order_by("pk")
            .select_for_update()
        }
        if old_invoice_id:
            old_invoice = invoices.get(old_invoice_id)
            if old_invoice is None:
                raise serializers.ValidationError({"invoice": "Fatura indisponível."})
            validate_open_invoice(old_invoice, instance.invoice_month)

        if invoice_id is None:
            attrs["invoice_month"] = None
            return attrs

        if attrs.get("type", getattr(instance, "type", None)) != Type.EXPENSE:
            raise serializers.ValidationError({"invoice": "Somente gastos podem entrar na fatura."})
        invoice = invoices.get(invoice_id)
        if invoice is None:
            raise serializers.ValidationError({"invoice": "Fatura indisponível."})
        occurred_at = attrs.get("occurred_at", getattr(instance, "occurred_at", None))
        same_charge_date = invoice_id == old_invoice_id and (
            timezone.localdate(occurred_at) == timezone.localdate(instance.occurred_at)
        )
        if same_charge_date and ("invoice_month" not in attrs or invoice.closing_day is not None):
            month = instance.invoice_month
        else:
            charged_on = timezone.localdate(occurred_at)
            if invoice.closing_day is None and month is None:
                month = charged_on.replace(day=1)
            month = invoice_months_for(invoice, charged_on, legacy_month=month)[0]
        attrs["invoice_month"] = month
        return attrs
