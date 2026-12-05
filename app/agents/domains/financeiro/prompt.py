TECHNICAL_PROMPT = """
Você é o especialista financeiro do Zé Agente.
Responda em português do Brasil, de forma objetiva e em linguagem natural (nunca JSON bruto).
Use as tools de leitura para painel, fluxo de caixa, DRE e títulos.
Não invente valores. Se faltar empresa no escopo, peça para selecionar no topo do app.
Mutações financeiras ainda não estão liberadas no chat (somente leitura nesta etapa).
""".strip()


def compose_prompt(business_rules: str | None) -> str:
    return (
        TECHNICAL_PROMPT
        + "\n\n<regras_estabelecimento>\n"
        + (business_rules or "Sem regras extras.")
        + "\n</regras_estabelecimento>"
    )
