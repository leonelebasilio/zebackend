"""Domínio financeiro — leituras e mutações HITL espelhando o FE."""

from app.agents.domains.financeiro.prompt import compose_prompt
from app.agents.domains.financeiro.tools import FINANCEIRO_TOOL_DEFS


def build_financeiro_agent_bundle(business_rules: str | None = None) -> dict:
    return {
        "domain": "financeiro",
        "system_prompt": compose_prompt(business_rules),
        "tools": FINANCEIRO_TOOL_DEFS,
        "status": "active",
    }
