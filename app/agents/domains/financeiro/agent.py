"""Stub Etapa 6 — domínio financeiro."""

from app.agents.domains.financeiro.prompt import compose_prompt


def build_financeiro_agent_bundle(business_rules: str | None = None) -> dict:
    return {
        "domain": "financeiro",
        "system_prompt": compose_prompt(business_rules),
        "tools": [],
        "status": "stub",
    }
