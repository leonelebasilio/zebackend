from app.agents.domains.vendas.prompt import compose_prompt
from app.agents.domains.vendas.tools import VENDAS_TOOL_DEFS


def build_vendas_agent_bundle(business_rules: str | None = None) -> dict:
    """Pacote do domínio vendas (prompt + tools). ADK wrapping opcional."""
    return {
        "domain": "vendas",
        "system_prompt": compose_prompt(business_rules),
        "tools": VENDAS_TOOL_DEFS,
    }
