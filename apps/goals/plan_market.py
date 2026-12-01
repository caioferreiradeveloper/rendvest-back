import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from http.client import HTTPException
from urllib.request import Request, urlopen

from django.core.cache import cache
from rest_framework.exceptions import NotFound

from apps.investments.bolsai import MarketDataUnavailable, get_market_data
from apps.investments.brapi import fetch_brapi

ASSETS = (
    ("PETR4", "Ação"),
    ("VALE3", "Ação"),
    ("ITUB4", "Ação"),
    ("TRXF11", "FII"),
    ("KNCR11", "FII"),
    ("MXRF11", "FII"),
)


def number(value):
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return result if result.is_finite() and result >= 0 else None


def day(value):
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def objects(value):
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def bcb_rate(series):
    key = f"goals:bcb:{series}"
    cached = cache.get(key)
    if cached is not None:
        return cached
    try:
        url = f"https://api.bcb.gov.br/dados/serie/bcdata.sgs.{series}/dados/ultimos/1?formato=json"
        with urlopen(url, timeout=4) as response:
            row = objects(json.load(response))[0]
        value = number(row.get("valor"))
        observed = datetime.strptime(row["data"], "%d/%m/%Y").date()
    except (OSError, HTTPException, ValueError, IndexError, KeyError, TypeError):
        return None
    if value is None or value > 100:
        return None
    result = {"value": float(value), "date": observed.isoformat()}
    cache.set(key, result, 3600)
    return result


def brapi(path):
    try:
        return fetch_brapi(path)
    except (MarketDataUnavailable, NotFound):
        return {}


def bolsai(path):
    try:
        return get_market_data(path, timeout=900, quote=True)
    except (MarketDataUnavailable, NotFound):
        return {}


def yahoo_fund_distributions(symbol):
    path = f"finance/chart/{symbol}.SA?range=2y&interval=1mo&events=div%2Csplits"
    request = Request(
        f"https://query1.finance.yahoo.com/v8/{path}",
        headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
    )
    try:
        with urlopen(request, timeout=4) as response:
            result = json.load(response)["chart"]["result"][0]
        cash_events = result.get("events", {}).get("dividends", {})
        return [
            {
                "exDate": datetime.fromtimestamp(row["date"], UTC).date().isoformat(),
                "rate": row["amount"],
                "label": "Rendimento",
            }
            for row in cash_events.values()
            if isinstance(row, dict)
            and isinstance(row.get("date"), int | float)
            and "amount" in row
        ]
    except (OSError, HTTPException, ValueError, IndexError, KeyError, TypeError, AttributeError):
        return []


def asset_snapshot(symbol, kind, today, stock_quotes=None):
    key = f"goals:market:v3:{symbol}:{today}"
    cached = cache.get(key)
    if cached is not None:
        return cached

    quotes = [row for row in stock_quotes or [] if row.get("symbol") == symbol] or objects(
        brapi(f"quote/{symbol}?dividends=true").get("results")
    )
    if not quotes:
        quotes = objects(brapi(f"quote/{symbol}").get("results"))
    quote = next((row for row in quotes if row.get("symbol") == symbol), {})
    price = number(quote.get("regularMarketPrice"))
    quote_date = day(quote.get("regularMarketTime"))

    if not price or not quote_date:
        fallback = bolsai(f"stocks/{symbol}/quote")
        price, quote_date = number(fallback.get("close")), day(fallback.get("trade_date"))
    if quote_date and quote_date > today:
        quote_date = None

    dividend_data = quote.get("dividendsData")
    dividends = (
        objects(dividend_data.get("cashDividends")) if isinstance(dividend_data, dict) else []
    )
    if kind == "FII":
        fund = brapi(f"v2/fii/dividends?symbols={symbol}")
        dividends = [
            row for row in objects(fund.get("dividends")) if row.get("symbol") == symbol
        ] or dividends
    if not any(day(row.get("paymentDate")) for row in dividends):
        endpoint = f"fiis/{symbol}/distributions" if kind == "FII" else f"dividends/{symbol}"
        fallback = bolsai(f"{endpoint}?years=2")
        dividends = [
            {
                "paymentDate": row.get("payment_date"),
                "rate": row.get("value_per_share"),
                "label": row.get("type"),
            }
            for row in objects(fallback.get("payments"))
        ] or dividends
    date_basis = "payment"
    if kind == "FII" and not any(
        (paid_on := day(row.get("paymentDate"))) and paid_on <= today for row in dividends
    ):
        dividends = yahoo_fund_distributions(symbol)
        date_basis = "ex"
    payments = set()
    for row in dividends:
        paid_on = day(row.get("exDate" if date_basis == "ex" else "paymentDate"))
        rate = number(row["rawRate"] if row.get("rawRate") is not None else row.get("rate"))
        label = str(row.get("label") or "Provento")
        if not paid_on or paid_on > today or not rate or "AMORT" in label.upper():
            continue
        payments.add((paid_on, rate, label))
    latest = max(payments) if payments else None
    recent = [rate for paid_on, rate, _ in payments if today - timedelta(days=365) < paid_on]
    first_month = 12 * (today.year - 1) + today.month
    monthly_yields = [Decimal("0")] * 12
    completed_months_with_payments = False
    if price and quote_date:
        for paid_on, rate, _ in payments:
            # If only the ex-date is available, model cash at the next month's end.
            calendar_month = 12 * paid_on.year + paid_on.month + (date_basis == "ex")
            offset = calendar_month - first_month
            if 0 <= offset < 12:
                monthly_yields[(calendar_month - 1) % 12] += rate / price
                completed_months_with_payments = True
    result = {
        "monthly_yields": [float(value) for value in monthly_yields]
        if completed_months_with_payments
        else None,
        "ticker": symbol,
        "dividend_date_basis": date_basis,
        "kind": kind,
        "price": float(price) if price and quote_date else None,
        "quote_date": quote_date.isoformat() if price and quote_date else None,
        "last_payment": (
            {"date": latest[0].isoformat(), "amount": float(latest[1]), "label": latest[2]}
            if latest
            else None
        ),
        "yield_12m_pct": float(sum(recent) / price * 100)
        if recent and price and quote_date
        else None,
    }
    if price and latest:
        cache.set(key, result, 900)
    return result


def market_snapshot(today):
    with ThreadPoolExecutor(max_workers=9) as executor:
        rates = {
            name: executor.submit(bcb_rate, code)
            for name, code in (("cdi", 4389), ("selic", 1178), ("savings", 195))
        }
        funds = [
            executor.submit(asset_snapshot, symbol, kind, today)
            for symbol, kind in ASSETS
            if kind == "FII"
        ]
        symbols = ",".join(symbol for symbol, kind in ASSETS if kind == "Ação")
        stock_quotes = objects(brapi(f"quote/{symbols}?dividends=true").get("results"))
        stocks = [
            executor.submit(asset_snapshot, symbol, kind, today, stock_quotes)
            for symbol, kind in ASSETS
            if kind == "Ação"
        ]
        return {name: future.result() for name, future in rates.items()}, [
            future.result() for future in stocks + funds
        ]
