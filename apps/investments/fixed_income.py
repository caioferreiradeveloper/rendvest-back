import json
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import urlopen

from django.core.cache import cache
from django.db import transaction
from django.db.models import Exists, OuterRef, Q, Subquery, Sum
from django.db.models.functions import Coalesce, TruncMonth
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import APIException
from rest_framework.generics import ListCreateAPIView, RetrieveUpdateAPIView
from rest_framework.response import Response
from rest_framework.views import APIView

from core.enums import Type

from .cashflow import record_investment_movement, record_purchase
from .models import FixedIncomeEntry, Investment

CDI = "cdi"
FIXED = "prefixado"
SELIC = "selic"
IPCA = "ipca"
TR = "tr"
CUSTOM = "manual"
BANK_INDEXES = (CDI, FIXED, IPCA, TR, SELIC, CUSTOM)

# Product families from Tesouro Direto and Portal do Investidor (CVM).
PRODUCTS = {
    "tesouro_selic": ("Tesouro Selic", (SELIC,)),
    "tesouro_reserva": ("Tesouro Reserva", (SELIC,)),
    "tesouro_prefixado": ("Tesouro Prefixado", (FIXED,)),
    "tesouro_prefixado_juros": ("Tesouro Prefixado com juros semestrais", (FIXED,)),
    "tesouro_ipca": ("Tesouro IPCA+", (IPCA,)),
    "tesouro_ipca_juros": ("Tesouro IPCA+ com juros semestrais", (IPCA,)),
    "tesouro_renda": ("Tesouro RendA+", (IPCA,)),
    "tesouro_educa": ("Tesouro Educa+", (IPCA,)),
    "tesouro_outro": ("Outro título do Tesouro Direto", BANK_INDEXES),
    "cdb": ("CDB", BANK_INDEXES),
    "rdb": ("RDB", BANK_INDEXES),
    "lci": ("LCI", BANK_INDEXES),
    "lca": ("LCA", BANK_INDEXES),
    "lcd": ("LCD", BANK_INDEXES),
    "lc": ("Letra de Câmbio", BANK_INDEXES),
    "lf": ("Letra Financeira", BANK_INDEXES),
    "lig": ("LIG", BANK_INDEXES),
    "dpge": ("DPGE", BANK_INDEXES),
    "ldi": ("Letra de Desenvolvimento Imobiliário", BANK_INDEXES),
    "cri": ("CRI", BANK_INDEXES),
    "cra": ("CRA", BANK_INDEXES),
    "debenture": ("Debênture", BANK_INDEXES),
    "debenture_incentivada": ("Debênture incentivada", BANK_INDEXES),
    "poupanca": ("Poupança", (CUSTOM,)),
    "fundo": ("Fundo de renda fixa", (CUSTOM,)),
    "etf": ("ETF de renda fixa", (CUSTOM,)),
    "outro": ("Outro investimento de renda fixa", BANK_INDEXES),
}
INDEXERS = {
    CDI: "% do CDI",
    FIXED: "Prefixado",
    SELIC: "Selic + taxa contratada",
    IPCA: "IPCA + taxa contratada",
    TR: "TR + taxa contratada",
    CUSTOM: "Taxa mensal informada",
}
MONEY = Decimal("0.01")
ZERO = Decimal("0.00")
ONE = Decimal(1)
YEAR = ONE / 12
DAY = ONE / 252
WITHDRAWAL_KINDS = (
    FixedIncomeEntry.Kind.WITHDRAW_PRINCIPAL,
    FixedIncomeEntry.Kind.WITHDRAW_YIELD,
    FixedIncomeEntry.Kind.WITHDRAW_TOTAL,
)
BCB_SERIES = {CDI: 12, SELIC: 432, IPCA: 433, TR: 226}
MAX_MONEY = Decimal("999999999999.99")


def projection(investment, balance, *, daily=False):
    if investment.rate is None or not investment.indexer:
        return None
    if investment.maturity_date and investment.maturity_date <= timezone.localdate():
        return ZERO
    rate = investment.rate / 100
    reference = (investment.reference_rate or ZERO) / 100
    match investment.indexer:
        case "cdi":
            factor = (ONE + ((ONE + reference) ** DAY - ONE) * rate) ** 21
        case "selic":
            factor = ((ONE + reference) * (ONE + rate)) ** YEAR
        case "ipca" | "tr":
            factor = (ONE + reference) * (ONE + rate) ** YEAR
        case "prefixado":
            factor = (ONE + rate) ** YEAR
        case _:
            factor = ONE + rate
    if daily:
        factor = factor ** (ONE / 21)
    return (balance * (factor - ONE)).quantize(MONEY, rounding=ROUND_HALF_UP)


def portfolio(user):
    return Investment.objects.filter(user=user, type__in=("fixed", "treasury"))


def investment_balance(investment):
    return investment.amount + getattr(investment, "confirmed_yield", ZERO) - getattr(
        investment, "withdrawn_yield", ZERO
    )


def totals():
    monthly = FixedIncomeEntry.objects.filter(
        investment_id=OuterRef("investment_id"), kind=FixedIncomeEntry.Kind.MONTHLY
    ).annotate(month=TruncMonth("date")).filter(month=OuterRef("month"))
    counted_returns = (
        FixedIncomeEntry.objects.filter(investment_id=OuterRef("pk"))
        .annotate(month=TruncMonth("date"), has_monthly=Exists(monthly))
        .filter(
            Q(kind=FixedIncomeEntry.Kind.MONTHLY)
            | Q(kind=FixedIncomeEntry.Kind.RETURN, has_monthly=False)
        )
        .order_by()
        .values("investment_id")
        .annotate(amount_sum=Sum("amount"))
        .values("amount_sum")
    )
    return {
        "confirmed_yield": Coalesce(Subquery(counted_returns), ZERO),
        "withdrawn_yield": Sum(
            "fixed_income_entries__amount",
            filter=Q(fixed_income_entries__kind=FixedIncomeEntry.Kind.WITHDRAW_YIELD),
            default=ZERO,
        ) + Sum("fixed_income_entries__withdrawn_yield_amount", default=ZERO),
    }


class FixedIncomeSerializer(serializers.ModelSerializer):
    product = serializers.ChoiceField(choices=tuple(PRODUCTS))
    indexer = serializers.ChoiceField(choices=tuple(INDEXERS))
    bank = serializers.CharField(max_length=120)
    rate = serializers.DecimalField(
        max_digits=8, decimal_places=4, min_value=Decimal("-99"), max_value=Decimal("1000")
    )
    reference_rate = serializers.DecimalField(
        max_digits=8,
        decimal_places=4,
        min_value=Decimal("-99"),
        max_value=Decimal("100"),
        required=False,
        allow_null=True,
    )
    amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=ZERO)
    confirmed_yield = serializers.DecimalField(
        max_digits=None,
        decimal_places=2,
        read_only=True,
        default=ZERO,
    )
    balance = serializers.SerializerMethodField()
    available_yield = serializers.SerializerMethodField()
    daily_estimate = serializers.SerializerMethodField()
    monthly_estimate = serializers.SerializerMethodField()

    class Meta:
        model = Investment
        fields = (
            "id",
            "type",
            "asset",
            "bank",
            "product",
            "indexer",
            "rate",
            "reference_rate",
            "amount",
            "invested_at",
            "maturity_date",
            "confirmed_yield",
            "balance",
            "available_yield",
            "daily_estimate",
            "monthly_estimate",
        )
        read_only_fields = ("type",)

    def get_balance(self, investment):
        return str(investment_balance(investment).quantize(MONEY))

    def get_available_yield(self, investment):
        available = max(ZERO, investment_balance(investment) - investment.amount)
        return str(available.quantize(MONEY))

    def get_daily_estimate(self, investment):
        value = projection(investment, investment_balance(investment), daily=True)
        return str(value) if value is not None else None

    def get_monthly_estimate(self, investment):
        value = projection(investment, investment_balance(investment))
        return str(value) if value is not None else None

    def validate_amount(self, amount):
        if amount < MONEY and (not self.instance or self.instance.amount != ZERO):
            raise serializers.ValidationError("Informe um valor aplicado positivo.")
        return amount

    def validate(self, attrs):
        if self.instance and (
            self.instance.purchase_transaction_id or self.instance.fixed_income_entries.exists()
        ):
            for field in ("amount", "invested_at"):
                if field in attrs and attrs[field] != getattr(self.instance, field):
                    raise serializers.ValidationError(
                        {field: "Atualize o valor aplicado pelo histórico. A data original é preservada."}
                    )
        product = attrs["product"]
        indexer = attrs["indexer"]
        treasury = product.startswith("tesouro_")
        maturity = attrs.get("maturity_date", getattr(self.instance, "maturity_date", None))
        invested_at = attrs.get("invested_at", getattr(self.instance, "invested_at", None))
        if invested_at > timezone.localdate():
            raise serializers.ValidationError({"invested_at": "Informe uma data até hoje."})
        if (treasury and maturity is None) or (maturity and maturity < invested_at):
            raise serializers.ValidationError(
                {"maturity_date": "Informe um vencimento a partir da data da aplicação."}
            )
        if indexer not in PRODUCTS[product][1]:
            raise serializers.ValidationError({"indexer": "Indexador incompatível com o produto."})
        reference = attrs.get("reference_rate")
        if indexer in (CDI, SELIC, IPCA, TR):
            if reference is None or (indexer in (CDI, SELIC, TR) and reference < 0):
                raise serializers.ValidationError(
                    {"reference_rate": "Informe a taxa de referência."}
                )
        else:
            attrs["reference_rate"] = None
        if indexer == CDI and attrs["rate"] <= 0:
            raise serializers.ValidationError({"rate": "Informe um percentual do CDI positivo."})
        attrs["type"] = Investment.Type.TREASURY if treasury else Investment.Type.FIXED
        return attrs


class FixedIncomeListView(ListCreateAPIView):
    serializer_class = FixedIncomeSerializer
    pagination_class = None

    def get_queryset(self):
        return portfolio(self.request.user).annotate(**totals())

    @transaction.atomic
    def perform_create(self, serializer):
        record_purchase(serializer, user=self.request.user, category="Aplicação em renda fixa")


class FixedIncomeDetailView(RetrieveUpdateAPIView):
    serializer_class = FixedIncomeSerializer
    http_method_names = ["get", "put", "head", "options"]

    def get_queryset(self):
        return portfolio(self.request.user).annotate(**totals())

    @transaction.atomic
    def update(self, request, *args, **kwargs):
        get_object_or_404(portfolio(request.user).select_for_update(), pk=kwargs["pk"])
        return super().update(request, *args, **kwargs)


class EntrySerializer(serializers.ModelSerializer):
    class Meta:
        model = FixedIncomeEntry
        fields = ("id", "kind", "date", "amount")


class WithdrawalSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=WITHDRAWAL_KINDS)
    amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=MONEY)
    request_id = serializers.UUIDField()


class FixedIncomeEntriesView(APIView):
    def get(self, request, pk):
        investment = get_object_or_404(portfolio(request.user), pk=pk)
        return Response(EntrySerializer(investment.fixed_income_entries.all(), many=True).data)

    @transaction.atomic
    def post(self, request, pk):
        investment = get_object_or_404(portfolio(request.user).select_for_update(), pk=pk)
        withdrawal = WithdrawalSerializer(data=request.data)
        withdrawal.is_valid(raise_exception=True)
        kind, amount, request_id = (
            withdrawal.validated_data[key] for key in ("kind", "amount", "request_id")
        )
        previous = investment.fixed_income_entries.filter(request_id=request_id).first()
        updated = portfolio(request.user).annotate(**totals()).get(pk=pk)
        if previous:
            if previous.kind != kind or previous.amount != amount:
                raise serializers.ValidationError({"request_id": "Esta retirada já foi registrada."})
            return Response(FixedIncomeSerializer(updated).data)

        balance = investment_balance(updated)
        available_yield = max(ZERO, balance - updated.amount)
        if kind == FixedIncomeEntry.Kind.WITHDRAW_PRINCIPAL:
            available = min(updated.amount, balance)
        elif kind == FixedIncomeEntry.Kind.WITHDRAW_YIELD:
            available = available_yield
        else:
            available = balance
        if amount > available:
            raise serializers.ValidationError(
                {"amount": "O valor da retirada excede o saldo disponível."}
            )

        is_total_withdrawal = kind == FixedIncomeEntry.Kind.WITHDRAW_TOTAL
        yield_portion = min(amount, available_yield) if is_total_withdrawal else ZERO
        today = timezone.localdate()
        investment.fixed_income_entries.create(
            kind=kind,
            date=today,
            amount=amount,
            request_id=request_id,
            withdrawn_yield_amount=yield_portion,
        )
        record_investment_movement(
            user=request.user,
            kind=Type.INCOME,
            amount=amount,
            date=today,
            category=FixedIncomeEntry.Kind(kind).label,
            description=investment.asset,
            bank=investment.bank,
        )
        if kind != FixedIncomeEntry.Kind.WITHDRAW_YIELD:
            investment.amount -= amount - yield_portion
            investment.save(update_fields=["amount"])
        updated = portfolio(request.user).annotate(**totals()).get(pk=pk)
        return Response(FixedIncomeSerializer(updated).data)

    @transaction.atomic
    def put(self, request, pk):
        investment = get_object_or_404(portfolio(request.user).select_for_update(), pk=pk)
        entry = EntrySerializer(data=request.data)
        entry.is_valid(raise_exception=True)
        kind, date, amount = (entry.validated_data[key] for key in ("kind", "date", "amount"))
        if kind in WITHDRAWAL_KINDS:
            raise serializers.ValidationError({"kind": "Use a operação de retirada."})
        if not investment.invested_at <= date <= timezone.localdate():
            raise serializers.ValidationError(
                {"date": "Informe uma data entre a aplicação e hoje."}
            )
        entries = investment.fixed_income_entries
        if kind == FixedIncomeEntry.Kind.PRINCIPAL:
            if date != timezone.localdate() or amount < MONEY:
                raise serializers.ValidationError(
                    {"amount": "Informe um valor positivo para o total aplicado de hoje."}
                )
        elif kind == FixedIncomeEntry.Kind.MONTHLY:
            recorded = entries.filter(
                kind=kind, date__year=date.year, date__month=date.month
            ).first()
            if recorded:
                date = recorded.date

        entries.update_or_create(kind=kind, date=date, defaults={"amount": amount})
        if kind == FixedIncomeEntry.Kind.PRINCIPAL:
            investment.amount = amount
            investment.save(update_fields=["amount"])

        updated = portfolio(request.user).annotate(**totals()).get(pk=pk)
        if not ZERO <= investment_balance(updated) <= MAX_MONEY:
            raise serializers.ValidationError({"amount": "O saldo resultante está fora do limite."})
        return Response(FixedIncomeSerializer(updated).data)


class FixedIncomeCatalogView(APIView):
    def get(self, request):
        return Response(
            {
                "products": [
                    {
                        "value": key,
                        "label": label,
                        "indexers": indexers,
                        "requires_maturity": key.startswith("tesouro_"),
                    }
                    for key, (label, indexers) in PRODUCTS.items()
                ],
                "indexers": [{"value": key, "label": label} for key, label in INDEXERS.items()],
            }
        )


class ReferenceUnavailable(APIException):
    status_code = 503
    default_detail = "Taxa indisponível no Banco Central. Você pode informá-la manualmente."


def fetch_reference_rate(indexer, today):
    start = today - timedelta(days=90)
    query = urlencode({
        "formato": "json",
        "dataInicial": start.strftime("%d/%m/%Y"),
        "dataFinal": today.strftime("%d/%m/%Y"),
    })
    url = (
        f"https://api.bcb.gov.br/dados/serie/bcdata.sgs.{BCB_SERIES[indexer]}"
        f"/dados?{query}"
    )
    try:
        with urlopen(url, timeout=4) as response:
            observations = json.loads(response.read(16_384))
        readings = (
            (datetime.strptime(row["data"], "%d/%m/%Y").date(), row["valor"])
            for row in observations
        )
        date, value = max(
            (reading for reading in readings if reading[0] <= today),
            key=lambda reading: reading[0],
        )
        rate = Decimal(value)
        if not rate.is_finite():
            raise ValueError("Taxa inválida")
        if indexer == CDI:
            rate = ((ONE + rate / 100) ** 252 - ONE) * 100
        return {"date": date.isoformat(), "rate": str(rate.quantize(Decimal("0.0001")))}
    except (
        URLError,
        OSError,
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        InvalidOperation,
    ) as exc:
        raise ReferenceUnavailable() from exc


class FixedIncomeReferenceView(APIView):
    def get(self, request, indexer):
        if indexer not in BCB_SERIES:
            raise serializers.ValidationError({"indexer": "Indexador sem série de referência."})
        today = timezone.localdate()
        key = f"investments:fixed-income:reference:{indexer}:{today.isoformat()}"
        return Response(
            cache.get_or_set(key, lambda: fetch_reference_rate(indexer, today), timeout=3600)
        )
