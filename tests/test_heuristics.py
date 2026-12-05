from app.agents.ze_orchestrator.agent import _heuristic_intent, _is_help_or_greeting, _summarize_tool


def test_help_greeting():
    assert _is_help_or_greeting("ola boa noite .. quais funções vc consegue me ajudar")
    assert _is_help_or_greeting("oi")
    assert not _is_help_or_greeting("liste pedidos abertos")


def test_listar_pedidos():
    intent = _heuristic_intent("liste pedidos abertos")
    assert intent is not None
    assert intent["name"] == "listar_pedidos"
    assert intent["args"]["status"] == "aberto"


def test_listar_variantes():
    for msg in ("Listar pedidos", "mostra os pedidos abertos", "quais pedidos abertos?"):
        intent = _heuristic_intent(msg)
        assert intent is not None
        assert intent["name"] == "listar_pedidos"


def test_cancelar_pedido():
    pid = "11111111-2222-3333-4444-555555555555"
    intent = _heuristic_intent(f"cancele o pedido {pid}")
    assert intent is not None
    assert intent["name"] == "cancelar_pedido"
    assert intent["args"]["pedido_id"] == pid


def test_summarize_listar():
    text = _summarize_tool(
        "listar_pedidos",
        [{"numero": 12, "status": "aberto", "total": 25.5, "cliente_nome": "Ana"}],
    )
    assert "12" in text
    assert "aberto" in text
