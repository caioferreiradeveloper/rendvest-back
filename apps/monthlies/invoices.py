from rest_framework import serializers

from apps.monthlies.models import Monthly, day_of_month, move_month


class InvoiceField(serializers.PrimaryKeyRelatedField):
    def __init__(self, **kwargs):
        super().__init__(queryset=Monthly.objects.none(), **kwargs)

    def get_queryset(self):
        request = self.context.get("request")
        if request and request.user.is_authenticated:
            return Monthly.objects.filter(user=request.user, is_invoice=True)
        return super().get_queryset()


def validate_open_invoice(invoice, month):
    if invoice.due_date_for(month) is None:
        raise serializers.ValidationError({"invoice_month": "A fatura não vence neste mês."})
    if invoice.settlements.filter(month=month).exists():
        raise serializers.ValidationError({"invoice_month": "A fatura deste mês já foi paga."})


def invoice_months_for(invoice, charged_on, installments=1, legacy_month=None):
    if invoice.closing_day is None and legacy_month is not None and installments == 1:
        validate_open_invoice(invoice, legacy_month)
        return [legacy_month]

    month = legacy_month if invoice.closing_day is None and legacy_month else charged_on
    month = max(month.replace(day=1), invoice.start_date.replace(day=1))
    paid_months = set(invoice.settlements.filter(month__gte=month).values_list("month", flat=True))
    months = []
    while True:
        due_date = day_of_month(month, invoice.due_day or invoice.start_date.day)
        if invoice.end_date and due_date > invoice.end_date:
            break
        closing_date = invoice.closing_date_for(month)
        if (
            due_date >= invoice.start_date
            and month not in paid_months
            and (closing_date is None or charged_on <= closing_date)
        ):
            months.append(month)
            if len(months) == installments:
                return months
        if month.year == 9999 and month.month == 12:
            break
        month = move_month(month, 1)

    raise serializers.ValidationError(
        {"invoice_month": "Não há ciclos de fatura disponíveis para todos os lançamentos."}
    )
