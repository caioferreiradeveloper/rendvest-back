from calendar import monthrange
from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.exceptions import APIException, NotFound
from rest_framework.response import Response
from rest_framework.views import APIView

from core.enums import Type

from .cashflow import record_investment_movement
from .funds import investment_ticker
from .models import FundIncome, Investment


class FundIncomeSerializer(serializers.ModelSerializer):
    month = serializers.DateField(format="%Y-%m", input_formats=["%Y-%m"])
    received_on = serializers.DateField(write_only=True, required=False)
    amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.01"))

    class Meta:
        model = FundIncome
        fields = ("month", "amount", "received_on")


class FundIncomeAlreadyConfirmed(APIException):
    status_code = 409
    default_detail = "O rendimento deste FII já foi confirmado para o mês."


class FundIncomeView(APIView):
    def get_fund(self, user, ticker):
        ticker = investment_ticker(ticker)
        first_lot = Investment.objects.filter(user=user, type=Investment.Type.FII, asset__iexact=ticker).order_by(
            "invested_at"
        ).first()
        if first_lot is None:
            raise NotFound("Este FII não está na sua carteira.")
        return ticker, first_lot.invested_at

    @extend_schema(responses=FundIncomeSerializer(many=True))
    def get(self, request, ticker):
        ticker, _ = self.get_fund(request.user, ticker)
        history = FundIncome.objects.filter(user=request.user, ticker=ticker)
        return Response(FundIncomeSerializer(history, many=True).data)

    @extend_schema(request=FundIncomeSerializer, responses=FundIncomeSerializer)
    @transaction.atomic
    def put(self, request, ticker):
        ticker, invested_on = self.get_fund(request.user, ticker)
        serializer = FundIncomeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        month = serializer.validated_data["month"]
        today = timezone.localdate()
        if not invested_on.replace(day=1) <= month <= today.replace(day=1):
            raise serializers.ValidationError(
                {"month": "Escolha um mês entre a primeira aplicação e o mês atual."}
            )
        last_day = month.replace(day=monthrange(month.year, month.month)[1])
        received_on = serializer.validated_data.get("received_on", min(today, last_day))
        if received_on.replace(day=1) != month or not invested_on <= received_on <= today:
            raise serializers.ValidationError(
                {"received_on": "Informe uma data de recebimento válida para este mês."}
            )

        amount = serializer.validated_data["amount"]
        entry, created = FundIncome.objects.get_or_create(
            user=request.user, ticker=ticker, month=month, defaults={"amount": amount}
        )
        if not created:
            if entry.amount != amount:
                raise FundIncomeAlreadyConfirmed()
            return Response(FundIncomeSerializer(entry).data)

        record_investment_movement(
            user=request.user,
            kind=Type.INCOME,
            amount=amount,
            date=received_on,
            category="Rendimento de FII",
            description=f"{ticker} · {month:%m/%Y}",
        )
        return Response(FundIncomeSerializer(entry).data)
