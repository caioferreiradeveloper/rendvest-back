from decimal import Decimal

from apps.investments.fixed_income import CDI, investment_balance, totals
from apps.investments.models import Investment

CATEGORIES = {
    "fii": "Fundos imobiliários",
    "stock": "Ações",
    "treasury": "Tesouro Direto",
    "treasury_selic": "Tesouro Selic",
    "cdi": "Renda fixa atrelada ao CDI",
    "fixed": "Outros investimentos de renda fixa",
}
ZERO = Decimal("0.00")


def category_for(investment):
    if investment.type == Investment.Type.TREASURY and (
        investment.product == "tesouro_selic"
        or (not investment.product and investment.asset.casefold().startswith("tesouro selic"))
    ):
        return "treasury_selic"
    if investment.type == Investment.Type.FIXED and investment.indexer == CDI:
        return "cdi"
    return investment.type


def portfolio_metrics(user, today):
    amounts = dict.fromkeys(CATEGORIES, ZERO)
    total_invested = ZERO
    positions = (
        Investment.objects.filter(user=user, invested_at__lte=today).order_by().annotate(**totals())
    )
    for position in positions:
        total_invested += position.amount
        amounts[category_for(position)] += investment_balance(position)
    return {
        "total_invested": total_invested,
        "balance": sum(amounts.values(), ZERO),
        "allocation": [
            {"id": key, "category": label, "amount": amounts[key]}
            for key, label in CATEGORIES.items()
            if key != "fixed" or amounts[key] != ZERO
        ],
    }
