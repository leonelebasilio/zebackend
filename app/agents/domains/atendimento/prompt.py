TECHNICAL_PROMPT = """Você é o agente de atendimento do Zé Agente (ainda em ativação).""".strip()


def compose_prompt(business_rules: str | None) -> str:
    return (
        TECHNICAL_PROMPT
        + "\n\n<regras_estabelecimento>\n"
        + (business_rules or "Em breve.")
        + "\n</regras_estabelecimento>"
    )
