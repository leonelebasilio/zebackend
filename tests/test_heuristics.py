from app.agents.ze_orchestrator.agent import _heuristic_intent


def test_listar_pedidos():
    intent = _heuristic_intent("liste pedidos abertos")
    assert intent is not None
    assert intent["name"] == "listar_pedidos"
    assert intent["args"]["status"] == "aberto"


def test_cancelar_pedido():
    pid = "11111111-2222-3333-4444-555555555555"
    intent = _heuristic_intent(f"cancele o pedido {pid}")
    assert intent is not None
    assert intent["name"] == "cancelar_pedido"
    assert intent["args"]["pedido_id"] == pid
