import math
from calendar import monthrange
from datetime import date

VARIABLE_METHOD = (
    "A simulação repete os proventos por mês do calendário dos últimos 12 meses completos. "
    "Quando só há data ex, o crédito é estimado para o mês seguinte. "
    "O dinheiro é reinvestido no próprio ativo e o novo aporte entra depois dos proventos "
    "do mês. O primeiro período incompleto começa sem proventos. "
    "O cálculo admite frações teóricas, "
    "usa valores brutos e não desconta impostos, "
    "custos ou inflação. A carteira de referência supõe preços constantes. O teste de queda "
    "corta os proventos pela metade e reduz o preço de venda ao final em 20%. Na prática, "
    "preços, pagamentos e datas podem variar mais do que no teste."
)


def schedule_date(today, offset):
    year, month = divmod(today.year * 12 + today.month - 1 + offset, 12)
    return date(year, month + 1, min(today.day, monthrange(year, month + 1)[1]))


def project(name, assets, goal, amount, months, today, income_factor=1, sale_factor=1):
    result = {"name": name, "tickers": [asset["ticker"] for asset in assets]}
    if not months or any(asset["monthly_yields"] is None for asset in assets):
        return {**result, "monthly": None}

    dates = [schedule_date(today, offset) for offset in range(1, months + 1)]
    rates_by_asset = [
        [asset["monthly_yields"][day.month - 1] * income_factor for day in dates]
        for asset in assets
    ]
    if today.day != 1:
        for rates in rates_by_asset:
            rates[0] = 0  # O primeiro mês pode já ter perdido a data-com.
    count = len(assets)

    def simulate(monthly, record=False):
        balances = [float(amount) / count] * count
        payments = 0.0
        timeline = []
        for index, day in enumerate(dates):
            income = sum(balance * rates_by_asset[i][index] for i, balance in enumerate(balances))
            payments += income
            balances = [
                balance * (1 + rates_by_asset[i][index]) + monthly / count
                for i, balance in enumerate(balances)
            ]
            if record:
                ending = sum(balances) * (sale_factor if index == months - 1 else 1)
                timeline.append(
                    {
                        "date": day.isoformat(),
                        "income": round(income, 2),
                        "balance": round(ending, 2),
                    }
                )
        return sum(balances) * sale_factor, payments, timeline

    # O saldo final é linear em relação ao aporte mensal.
    starting_projection, _, _ = simulate(0)
    contribution_factors = []
    for rates in rates_by_asset:
        factor = 0.0
        for rate in rates:
            factor = factor * (1 + rate) + 1
        contribution_factors.append(factor)
    factor = math.fsum(contribution_factors) * sale_factor / count
    monthly = max(0, math.ceil((float(goal.target) - starting_projection) / factor * 100))
    if simulate(monthly / 100)[0] < float(goal.target) - 1e-8:
        monthly += 1
    ending, payments, timeline = simulate(monthly / 100, record=True)
    budget_gap = max(0, monthly - int(goal.budget * 100)) / 100 if goal.budget is not None else None
    return {
        **result,
        "monthly": monthly / 100,
        "budget_gap": budget_gap,
        "total_contributed": monthly * months / 100,
        "total_income": round(payments, 2),
        "ending_balance": round(ending, 2),
        "timeline": timeline,
    }


def variable_projections(goal, amount, months, today, market):
    stocks = [asset for asset in market if asset["kind"] == "Ação"]
    funds = [asset for asset in market if asset["kind"] == "FII"]
    cases = [(asset["ticker"], [asset], 1, 1) for asset in market] + [
        ("Carteira das três ações", stocks, 1, 1),
        ("Carteira dos três FIIs", funds, 1, 1),
        ("Carteira com ações e FIIs", market, 1, 1),
        ("Carteira mista · teste de queda", market, 0.5, 0.8),
    ]
    return [
        project(name, assets, goal, amount, months, today, income, sale)
        for name, assets, income, sale in cases
        if assets
    ]
