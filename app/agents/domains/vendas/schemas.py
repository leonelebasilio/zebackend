from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ListarPedidosIn(BaseModel):
    empresa_ids: list[str] = Field(default_factory=list)
    status: str | None = None
    limite: int = 30


class ObterPedidoIn(BaseModel):
    pedido_id: str


class BuscarCatalogoIn(BaseModel):
    empresa_id: str
    texto: str = ""
    tipo: str | None = None


class ListarClientesIn(BaseModel):
    empresa_ids: list[str] = Field(default_factory=list)
    texto: str | None = None


class ResumoVendasIn(BaseModel):
    conta_id: str
    empresa_ids: list[str] = Field(default_factory=list)
    de: str | None = None
    ate: str | None = None


class CancelarPedidoIn(BaseModel):
    pedido_id: str
    motivo: str = "Solicitado pelo agente"


class ConcluirPedidoIn(BaseModel):
    pedido_id: str


class AplicarDescontoIn(BaseModel):
    pedido_id: str
    valor: float
    motivo: str


class AbrirPedidoIn(BaseModel):
    empresa_id: str
    cliente_id: str | None = None
    origem: str = "pdv"
    mesa_id: str | None = None
    comanda_ids: list[str] | None = None


class AdicionarItemIn(BaseModel):
    pedido_id: str
    catalogo_item_id: str
    quantidade: float = 1
    observacao: str | None = None


class ToolResult(BaseModel):
    ok: bool = True
    data: Any = None
    pending_action: dict[str, Any] | None = None
    artifact: dict[str, Any] | None = None
    message: str | None = None
