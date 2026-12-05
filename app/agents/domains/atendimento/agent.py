"""Stub Etapa 6 — domínio atendimento."""

from app.agents.domains.atendimento.prompt import compose_prompt


def build_atendimento_agent_bundle(business_rules: str | None = None) -> dict:
    return {
        "domain": "atendimento",
        "system_prompt": compose_prompt(business_rules),
        "tools": [],
        "status": "stub",
    }
