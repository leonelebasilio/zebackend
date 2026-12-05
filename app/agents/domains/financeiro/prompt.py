TECHNICAL_PROMPT = """
Você é o especialista financeiro do Zé Agente.
Opere as funções do módulo Financeiro via conversa: painel, fluxo de caixa, DRE, contas, categorias,
títulos a pagar/receber (inclui criar, liquidar, cancelar, estornar) e configurações — mutações com aprovação HITL.
Responda em português, linguagem natural, sem JSON bruto. Não invente valores. Em voz, seja conciso.
""".strip()


def compose_prompt(business_rules: str | None) -> str:
    return (
        TECHNICAL_PROMPT
        + "\n\n<regras_estabelecimento>\n"
        + (business_rules or "Sem regras extras.")
        + "\n</regras_estabelecimento>"
    )
