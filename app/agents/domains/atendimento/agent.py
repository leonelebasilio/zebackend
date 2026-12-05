"""Domínio atendimento — Etapa 6 (contrato ativo, fila ainda em construção)."""

from app.agents.domains.atendimento.prompt import compose_prompt


def build_atendimento_agent_bundle(business_rules: str | None = None) -> dict:
    return {
        "domain": "atendimento",
        "system_prompt": compose_prompt(business_rules),
        "tools": [],
        "status": "active_contract",
    }
