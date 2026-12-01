import hashlib
import json
import math
import os
from decimal import ROUND_CEILING, Decimal
from http.client import HTTPException
from urllib.request import Request, urlopen

from django.core.cache import cache

from .plan_market import market_snapshot
from .projections import VARIABLE_METHOD, variable_projections

PLAN_INSTRUCTIONS = """
Você escreve para iniciantes no Brasil. Explique em português simples, com frases curtas.
Use exclusivamente os fatos do cenário fornecido. Os números foram calculados no servidor.
Escreva um resumo do caminho para a meta, explique se o orçamento cobre o aporte de
referência e escreva orientações práticas para comparar e acompanhar as alternativas.
Explique que Tesouro Direto é o programa e Tesouro Selic é um título do programa.
Diferencie liquidez, carência e vencimento. Explique que o percentual do CDI é uma
hipótese editável e que uma oferta pode limitar saldo, prazo e acesso à taxa.
Explique ações e FIIs em termos simples, incluindo que cotações oscilam, proventos
podem cair e o histórico não é previsão. Trate os tickers apenas como exemplos de
leitura de dados. Respeite as alocações ilustrativas do servidor. Quando não houver
parcela variável, explique o motivo. Não invente preço, rendimento, taxa, imposto,
empresa, garantia ou disponibilidade. Não dê ordens de compra ou venda.
Não copie números nem escreva percentuais no texto: a interface já os mostra.
Retorne resumo e orientações em texto simples, sem Markdown.
""".strip()


def explain_plan(context):
    key = next(
        (
            value
            for name in ("OPENAI_API_KEY", "Open_APIKEY", "OPEN_APIKEY", "OPEN_AI_API_KEY")
            if (value := os.environ.get(name, "").strip())
        ),
        "",
    )
    if not key:
        return None
    model = os.environ.get("OPENAI_GOAL_MODEL", "gpt-4.1-mini")
    prompt = json.dumps(context, ensure_ascii=False, sort_keys=True)
    fingerprint = hashlib.sha256(f"{model}:{PLAN_INSTRUCTIONS}:{prompt}".encode()).hexdigest()
    cache_key = f"goals:explanation:{fingerprint}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached
    fields = ("summary", "fixed_income", "variable_income", "next_steps")
    payload = {
        "model": model,
        "instructions": PLAN_INSTRUCTIONS,
        "input": prompt,
        "store": False,
        "max_output_tokens": 900,
        "text": {
            "format": {
                "type": "json_schema",
                "name": "goal_plan_explanation",
                "strict": True,
                "schema": {
                    "type": "object",
                    "properties": {field: {"type": "string"} for field in fields},
                    "required": list(fields),
                    "additionalProperties": False,
                },
            }
        },
    }
    request = Request(
        "https://api.openai.com/v1/responses",
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    try:
        with urlopen(request, timeout=12) as response:
            result = json.load(response)
        if result["status"] != "completed":
            return None
        for item in result["output"]:
            for part in item.get("content", []):
                if part["type"] != "output_text":
                    continue
                description = json.loads(part["text"])
                if all(
                    isinstance(description[field], str)
                    and 0 < len(description[field].strip()) <= 1200
                    for field in fields
                ):
                    cache.set(cache_key, description, 86400)
                    return description
    except (OSError, HTTPException, ValueError, TypeError, KeyError):
        return None
    return None


def monthly_contribution(target, amount, months, monthly_rate, taxable=False):
    if not months or monthly_rate is None:
        return None

    def growth(age):
        gains = math.expm1(age * math.log1p(monthly_rate))
        if taxable:
            days = round(age * 365.25 / 12)
            bracket = (
                0.225 if days <= 180 else 0.20 if days <= 360 else 0.175 if days <= 720 else 0.15
            )
            gains *= 1 - bracket
        return 1 + gains

    remaining = max(0, float(target) - float(amount) * growth(months))
    return math.ceil(remaining / sum(growth(age) for age in range(months)) * 100 - 1e-8) / 100


def make_plan(goal, amount, months, cdi_percent, today):
    rates, market = market_snapshot(today)
    reference = (
        ((goal.target - amount) / months).quantize(Decimal("0.01"), rounding=ROUND_CEILING)
        if months
        else None
    )
    budget_gap = (
        max(Decimal("0"), reference - goal.budget)
        if reference is not None and goal.budget is not None
        else None
    )
    cdi = rates["cdi"]
    selic = rates["selic"]
    savings = rates["savings"]
    cdb_rate = (
        math.expm1(
            21
            * math.log1p(
                math.expm1(math.log1p(cdi["value"] / 100) / 252) * float(cdi_percent) / 100
            )
        )
        if cdi
        else None
    )
    selic_rate = math.expm1(math.log1p(selic["value"] / 100) / 12) if selic else None
    scenarios = [
        {
            "name": "Tesouro Selic (Tesouro Direto)",
            "detail": "Acompanha a Selic. Confira o prazo de resgate e as taxas de custódia. "
            "O preço pode oscilar na venda antecipada.",
            "monthly": monthly_contribution(goal.target, amount, months, selic_rate, True),
            "rate": selic,
            "rate_label": "Selic efetiva ao ano",
        },
        {
            "name": f"CDB a {cdi_percent.normalize():f}% do CDI".replace(".", ","),
            "detail": "Confira carência, vencimento e limite de saldo da oferta. "
            "A simulação supõe a mesma taxa para todo o saldo e todos os aportes.",
            "monthly": monthly_contribution(goal.target, amount, months, cdb_rate, True),
            "rate": cdi,
            "rate_label": "CDI ao ano",
        },
        {
            "name": "Poupança",
            "detail": "O rendimento é creditado no aniversário do depósito.",
            "monthly": monthly_contribution(
                goal.target, amount, months, savings["value"] / 100 if savings else None
            ),
            "rate": savings,
            "rate_label": "Rendimento mensal observado",
        },
        {
            "name": "Outros títulos do Tesouro Direto",
            "detail": "Tesouro Prefixado e Tesouro IPCA+ podem oscilar na venda antes do "
            "vencimento. Compare títulos com vencimento compatível com a meta.",
            "monthly": None,
            "rate": None,
            "rate_label": None,
        },
    ]
    allocations = [{"name": "Renda fixa", "percent": 100}]
    if months >= 60 and goal.type != "emergency" and budget_gap == 0:
        allocations = [
            {"name": "Renda fixa", "percent": 80},
            {"name": "Ações diversificadas", "percent": 10},
            {"name": "FIIs diversificados", "percent": 10},
        ]
    if reference is not None:
        total_cents = int(reference * 100)
        assigned = 0
        for index, allocation in enumerate(allocations):
            cents = (
                total_cents - assigned
                if index == len(allocations) - 1
                else total_cents * allocation["percent"] // 100
            )
            allocation["monthly"] = cents / 100
            assigned += cents

    budget_status = (
        "prazo menor que um mês"
        if reference is None
        else "não informado"
        if budget_gap is None
        else "insuficiente"
        if budget_gap
        else "suficiente"
    )
    context = {
        "tipo_de_meta": goal.get_type_display(),
        "meses": months,
        "percentual_cdi": float(cdi_percent),
        "situacao_orcamento": budget_status,
        "classes_da_carteira_ilustrativa": [row["name"] for row in allocations],
        "cenarios_disponiveis": [row["name"] for row in scenarios if row["monthly"] is not None],
        "dados_da_bolsa": [
            {
                "classe": row["kind"],
                "cotacao_disponivel": row["price"] is not None,
                "provento_disponivel": row["last_payment"] is not None,
            }
            for row in market
        ],
    }
    projections = variable_projections(goal, amount, months, today, market)
    context["simulacoes_de_renda_variavel"] = any(row["monthly"] is not None for row in projections)
    description = explain_plan(context)
    generated = description is not None
    if not description:
        description = {
            "summary": (
                "Com menos de um mês até a data-alvo, compare o valor que falta com o "
                "dinheiro que você consegue separar agora."
                if reference is None
                else "Use o aporte sem rendimento como referência. Se ele não couber no orçamento, "
                "considere aumentar o prazo ou rever o valor da meta."
            ),
            "fixed_income": (
                "O Tesouro Direto é o programa de títulos públicos. O Tesouro Selic é um desses "
                "títulos. Compare quanto demora para resgatar, quando a aplicação vence e "
                "quanto sobra depois dos impostos."
            ),
            "variable_income": (
                "Ações representam uma parte de uma empresa. FIIs são fundos que investem em "
                "imóveis ou ativos ligados a imóveis. Os preços e os pagamentos variam. "
                "Os exemplos abaixo servem para entender como ler esses dados."
            ),
            "next_steps": (
                "Agende o aporte, acompanhe o saldo e revise a simulação quando a meta, "
                "o orçamento ou as taxas mudarem."
            ),
        }
    return {
        "months": months,
        "remaining": float(goal.target - amount),
        "monthly_reference": float(reference) if reference is not None else None,
        "monthly_budget_gap": float(budget_gap) if budget_gap is not None else None,
        "scenarios": scenarios,
        "allocations": allocations,
        "market": market,
        "variable_scenarios": projections,
        "variable_method": VARIABLE_METHOD,
        "asset_selection": "Três ações e três FIIs mais negociados por volume financeiro "
        "no ranking DataWise+ da B3 de setembro de 2026.",
        "description": description,
        "generated": generated,
        "method": (
            "Simulações com aportes no fim de cada mês e taxas constantes. O cálculo de CDB "
            "e Tesouro Selic aproxima o IR regressivo de cada aporte e desconsidera IOF e taxas. "
            "A renda variável tem simulações próprias, com hipóteses de proventos e oscilação."
        ),
        "portfolio_note": (
            "Carteira ilustrativa para um prazo de pelo menos cinco anos. A parte variável "
            "pode perder valor e pressupõe tolerância a perdas. Reduza a exposição à medida que "
            "a data-alvo se aproximar."
            if len(allocations) > 1
            else "O cenário mantém o dinheiro em renda fixa para priorizar previsibilidade. "
            "Para a reserva de emergência, priorize opções com resgate rápido."
        ),
        "sources": [
            {
                "label": "Ranking de ações e FIIs · B3 DataWise+",
                "url": "https://www.b3.com.br/pt_br/noticias/"
                "instituicoes-financeiras-ocupam-metade-do-top-10-de-acoes-em-setembro-na-b3-segundo-datawise.htm",
            },
            {"label": "Taxas · Banco Central", "url": "https://www.bcb.gov.br/estatisticas"},
            {
                "label": "Títulos e regras · Tesouro Direto",
                "url": "https://www.tesourodireto.com.br/",
            },
            {"label": "Cotações e proventos · brapi", "url": "https://brapi.dev/docs"},
            {"label": "Cotações e proventos · Bolsai", "url": "https://usebolsai.com/"},
            {"label": "Datas ex de proventos · Yahoo Finance", "url": "https://finance.yahoo.com/"},
        ],
    }
