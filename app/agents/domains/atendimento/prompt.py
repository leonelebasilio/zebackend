TECHNICAL_PROMPT = """
Você é o especialista de atendimento do Zé Agente.
A fila unificada de WhatsApp/Instagram ainda está em construção.
Responda em português, explique o que já existe no produto e o que vem a seguir.
Não invente conversas ou tickets. Sem tools nesta etapa — oriente o usuário com clareza.
""".strip()


def compose_prompt(business_rules: str | None) -> str:
    return (
        TECHNICAL_PROMPT
        + "\n\n<regras_estabelecimento>\n"
        + (business_rules or "Sem regras extras.")
        + "\n</regras_estabelecimento>"
    )
