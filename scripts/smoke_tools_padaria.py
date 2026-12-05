"""Suite completa de tools do agente na Padaria (CNPJ 87.598.798/7654-34).

Cobre leituras + mutações HITL (pending → approve → execute), com cenários
inspirados em supabase/scripts/seed_padaria.sql.
"""

from __future__ import annotations

import asyncio
import json
import time
import traceback
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from dotenv import dotenv_values
from jose import jwt

ROOT = Path(__file__).resolve().parents[1]

EMPRESA_ID = "aa0e8ddc-84f1-4e62-80f1-fcbe570990b0"
CONTA_ID = "c95c22a6-242a-40e5-8296-eb4dca64c1cd"
USER_ID = "852aad07-9a54-4659-90cc-ee5510fb9997"
CNPJ = "87598798765434"
TAG = f"TESTE_AGENTE_{date.today().isoformat()}"


def mint_token(secret: str) -> str:
    now = int(time.time())
    return jwt.encode(
        {
            "sub": USER_ID,
            "email": "leonel.basilio@gmail.com",
            "role": "authenticated",
            "aud": "authenticated",
            "iat": now,
            "exp": now + 7200,
        },
        secret,
        algorithm="HS256",
    )


def _id(obj: Any) -> str | None:
    if isinstance(obj, dict):
        for k in ("id", "pedido_id", "cliente_id", "caixa_id"):
            if obj.get(k):
                return str(obj[k])
        # nested
        for v in obj.values():
            if isinstance(v, dict) and v.get("id"):
                return str(v["id"])
    return None


def _pending_id(pending: dict[str, Any] | None) -> str | None:
    if not pending:
        return None
    return str(pending.get("id") or pending.get("pending_action_id") or "") or None


class Suite:
    def __init__(self, token: str):
        from app.agents.callbacks.security import execute_pending_action
        from app.agents.domains.financeiro.catalog import FINANCEIRO_CATALOG
        from app.agents.domains.financeiro.tools import run_financeiro_tool
        from app.agents.domains.vendas.catalog import VENDAS_CATALOG
        from app.agents.domains.vendas.tools import run_vendas_tool
        from app.core.supabase_client import SupabaseUserClient

        self.token = token
        self.client = SupabaseUserClient(token)
        self.run_vendas = run_vendas_tool
        self.run_fin = run_financeiro_tool
        self.execute_pending = execute_pending_action
        self.VENDAS = VENDAS_CATALOG
        self.FIN = FINANCEIRO_CATALOG
        self.rows: list[dict[str, Any]] = []
        self.ctx: dict[str, Any] = {
            "empresa_id": EMPRESA_ID,
            "conta_id": CONTA_ID,
            "empresa_ids": [EMPRESA_ID],
        }

    def log(
        self,
        domain: str,
        name: str,
        kind: str,
        ok: bool,
        detail: str = "",
        phase: str = "run",
    ) -> None:
        self.rows.append(
            {
                "domain": domain,
                "tool": name,
                "kind": kind,
                "phase": phase,
                "ok": ok,
                "detail": (detail or "")[:300],
            }
        )
        mark = "OK" if ok else "FAIL"
        print(f"[{mark}] {domain}/{name} ({kind}/{phase}) {detail[:180]}")

    async def ensure_empresa(self) -> None:
        empresas = await self.client.rpc("listar_empresas", {"p_conta_id": CONTA_ID})
        found = None
        for e in empresas or []:
            if str(e.get("id")) == EMPRESA_ID:
                found = e
                break
        cnpj = "".join(ch for ch in str((found or {}).get("cnpj") or "") if ch.isdigit())
        if not found or cnpj != CNPJ:
            raise RuntimeError(f"Padaria não encontrada/CNPJ divergente: {found}")
        self.log("setup", "empresa_padaria", "setup", True, f"{found.get('nome_fantasia')} CNPJ {cnpj}")

    async def approve_execute(self, pending: dict[str, Any], domain: str, tool: str) -> Any:
        pid = _pending_id(pending)
        if not pid:
            raise RuntimeError("pending sem id")
        action = await self.client.rpc("agent_obter_pending_action", {"p_id": pid})
        if not isinstance(action, dict):
            raise RuntimeError(f"pending não carregou: {action}")
        await self.client.rpc(
            "agent_decidir_pending_action",
            {"p_id": pid, "p_status": "approved", "p_note": f"smoke {TAG}", "p_result": None},
        )
        action["status"] = "approved"
        # ensure id field
        action["id"] = action.get("id") or pid
        try:
            result = await self.execute_pending(
                action=action,
                approver_token=self.token,
                approver_user_id=USER_ID,
            )
            self.log(domain, tool, "hitl", True, f"executed id={pid}", phase="execute")
            return result
        except Exception as exc:  # noqa: BLE001
            self.log(domain, tool, "hitl", False, f"execute: {exc}", phase="execute")
            raise

    async def hitl(
        self,
        domain: str,
        tool: str,
        args: dict[str, Any],
        *,
        expect_execute: bool = True,
    ) -> Any:
        try:
            if domain == "vendas":
                r = await self.run_vendas(
                    tool_name=tool,
                    args=args,
                    access_token=self.token,
                    tenant_id=CONTA_ID,
                    user_id=USER_ID,
                    empresa_ids=[EMPRESA_ID],
                    session_id=None,
                )
            else:
                r = await self.run_fin(
                    tool_name=tool,
                    args=args,
                    access_token=self.token,
                    empresa_ids=[EMPRESA_ID],
                    tenant_id=CONTA_ID,
                    user_id=USER_ID,
                    session_id=None,
                )
        except Exception as exc:  # noqa: BLE001
            self.log(domain, tool, "hitl", False, f"pending create: {exc}", phase="pending")
            return None

        if not r.ok or not r.pending_action:
            self.log(
                domain,
                tool,
                "hitl",
                False,
                f"sem pending: {r.message}",
                phase="pending",
            )
            return None
        self.log(domain, tool, "hitl", True, r.message or "pending", phase="pending")
        if not expect_execute:
            return r.pending_action
        try:
            return await self.approve_execute(r.pending_action, domain, tool)
        except Exception:  # noqa: BLE001
            return None

    async def read(self, domain: str, tool: str, args: dict[str, Any]) -> Any:
        try:
            if domain == "vendas":
                r = await self.run_vendas(
                    tool_name=tool,
                    args=args,
                    access_token=self.token,
                    tenant_id=CONTA_ID,
                    user_id=USER_ID,
                    empresa_ids=[EMPRESA_ID],
                )
            else:
                r = await self.run_fin(
                    tool_name=tool,
                    args=args,
                    access_token=self.token,
                    empresa_ids=[EMPRESA_ID],
                    tenant_id=CONTA_ID,
                    user_id=USER_ID,
                )
            n = (
                len(r.data)
                if isinstance(r.data, list)
                else ("obj" if isinstance(r.data, dict) else type(r.data).__name__)
            )
            self.log(domain, tool, "read", bool(r.ok), f"n={n} {(r.message or '')}")
            return r.data if r.ok else None
        except Exception as exc:  # noqa: BLE001
            self.log(domain, tool, "read", False, str(exc))
            return None

    async def bootstrap_context(self) -> None:
        cfg = await self.read("vendas", "obter_config_vendas", {"empresa_id": EMPRESA_ID})
        self.ctx["cfg_vendas"] = cfg
        caixa = await self.read("vendas", "obter_caixa", {"empresa_id": EMPRESA_ID})
        self.ctx["caixa"] = caixa
        clientes = await self.read("vendas", "listar_clientes", {"empresa_ids": [EMPRESA_ID], "texto": None})
        self.ctx["cliente_seed"] = (clientes or [None])[0] if isinstance(clientes, list) else None
        catalogo = await self.read("vendas", "listar_catalogo", {"empresa_ids": [EMPRESA_ID]})
        itens = []
        if isinstance(catalogo, dict):
            itens = catalogo.get("itens") or []
            cats = catalogo.get("categorias") or []
            self.ctx["categoria_seed"] = cats[0] if cats else None
        elif isinstance(catalogo, list):
            itens = catalogo
        self.ctx["item_seed"] = next((i for i in itens if i.get("tipo") == "produto"), itens[0] if itens else None)
        mesas = await self.read("vendas", "listar_mesas", {"empresa_ids": [EMPRESA_ID]})
        # listar_mesas pode devolver ambientes/mesas
        mesa = None
        ambiente = None
        if isinstance(mesas, list):
            for row in mesas:
                if isinstance(row, dict) and row.get("mesas"):
                    ambiente = row
                    livres = [m for m in row["mesas"] if (m.get("situacao") or "") == "livre"]
                    mesa = (livres or row["mesas"] or [None])[0]
                    break
                if isinstance(row, dict) and row.get("nome") and row.get("id") and "lugares" in row:
                    mesa = row
                    break
        self.ctx["mesa_seed"] = mesa
        self.ctx["ambiente_seed"] = ambiente
        comandas = await self.read("vendas", "listar_comandas", {"empresa_ids": [EMPRESA_ID]})
        livre = None
        if isinstance(comandas, list):
            livre = next((c for c in comandas if (c.get("situacao") or "") == "livre"), comandas[0] if comandas else None)
        self.ctx["comanda_seed"] = livre
        contas = await self.read("financeiro", "listar_contas_financeiras", {"empresa_id": EMPRESA_ID})
        self.ctx["conta_fin"] = (contas or [None])[0] if isinstance(contas, list) else None
        cats_f = await self.read("financeiro", "listar_categorias_financeiras", {"empresa_id": EMPRESA_ID})
        self.ctx["cat_fin"] = None
        if isinstance(cats_f, list):
            self.ctx["cat_fin"] = next(
                (c for c in cats_f if (c.get("natureza") or "") in {"receita", "despesa_operacional", "cmv"}),
                cats_f[0] if cats_f else None,
            )
        cfg_f = await self.read("financeiro", "obter_config_financeiro", {"empresa_id": EMPRESA_ID})
        self.ctx["cfg_fin"] = cfg_f

    async def run_all_reads(self) -> None:
        cid = _id(self.ctx.get("cliente_seed"))
        pid = None
        pedidos = await self.read(
            "vendas",
            "listar_pedidos",
            {"status": "aberto", "limite": 3, "empresa_ids": [EMPRESA_ID], "conta_id": CONTA_ID},
        )
        if isinstance(pedidos, list) and pedidos:
            pid = _id(pedidos[0])
        caixa_id = _id(self.ctx.get("caixa"))
        for t in self.VENDAS:
            if t["kind"] != "read":
                continue
            name = t["name"]
            if name in {
                "obter_config_vendas",
                "listar_catalogo",
                "listar_clientes",
                "listar_mesas",
                "listar_comandas",
                "obter_caixa",
                "listar_contas_financeiras",
            }:
                continue  # já no bootstrap
            args: dict[str, Any] = {
                "empresa_id": EMPRESA_ID,
                "empresa_ids": [EMPRESA_ID],
                "conta_id": CONTA_ID,
                "limite": 5,
                "texto": "pão",
                "consulta": "pedidos abertos padaria",
                "dominio": "vendas",
                "cliente_id": cid,
                "id": cid,
                "pedido_id": pid,
                "caixa_id": caixa_id,
                "status": "aberto",
            }
            await self.read("vendas", name, args)

        for t in self.FIN:
            if t["kind"] != "read":
                continue
            name = t["name"]
            if name in {"obter_config_financeiro", "listar_contas_financeiras", "listar_categorias_financeiras"}:
                continue
            tid = None
            if "receber" in name:
                rows = await self.read(
                    "financeiro",
                    "listar_titulos_receber",
                    {"empresa_id": EMPRESA_ID, "empresa_ids": [EMPRESA_ID], "limite": 1},
                )
                tid = _id((rows or [None])[0]) if isinstance(rows, list) else None
            if "pagar" in name and name.startswith("obter"):
                rows = await self.read(
                    "financeiro",
                    "listar_titulos_pagar",
                    {"empresa_id": EMPRESA_ID, "empresa_ids": [EMPRESA_ID], "limite": 1},
                )
                tid = _id((rows or [None])[0]) if isinstance(rows, list) else None
            args = {
                "empresa_id": EMPRESA_ID,
                "empresa_ids": [EMPRESA_ID],
                "titulo_id": tid,
                "id": tid,
                "limite": 5,
                "de": (date.today() - timedelta(days=30)).isoformat(),
                "ate": date.today().isoformat(),
            }
            if name.startswith("listar_titulos"):
                continue  # já acima quando necessário
            await self.read("financeiro", name, args)

    async def scenario_mutations(self) -> None:
        # --- catálogo (seed: Pães / item) ---
        cat = await self.hitl(
            "vendas",
            "salvar_categoria_catalogo",
            {"empresa_id": EMPRESA_ID, "nome": f"{TAG} Pães Especiais"},
        )
        cat_id = _id(cat)
        self.ctx["cat_teste"] = cat_id

        item = await self.hitl(
            "vendas",
            "salvar_item_catalogo",
            {
                "empresa_id": EMPRESA_ID,
                "item": {
                    "id": None,
                    "tipo": "produto",
                    "nome": f"{TAG} Pão Teste",
                    "preco": 7.5,
                    "custo": 2.0,
                    "comissao": 0,
                    "categoria_id": cat_id or _id(self.ctx.get("categoria_seed")),
                    "ativo": True,
                    "controla_estoque": False,
                },
            },
        )
        item_id = _id(item) or _id(self.ctx.get("item_seed"))
        self.ctx["item_teste"] = item_id

        # update item
        if item_id:
            await self.hitl(
                "vendas",
                "salvar_item_catalogo",
                {
                    "empresa_id": EMPRESA_ID,
                    "item": {
                        "id": item_id,
                        "tipo": "produto",
                        "nome": f"{TAG} Pão Teste Atualizado",
                        "preco": 8.0,
                        "custo": 2.2,
                        "comissao": 0,
                        "categoria_id": cat_id or _id(self.ctx.get("categoria_seed")),
                        "ativo": True,
                        "controla_estoque": False,
                    },
                },
            )

        # --- cliente ---
        cliente = await self.hitl(
            "vendas",
            "salvar_cliente",
            {
                "empresa_id": EMPRESA_ID,
                "nome": f"{TAG} Maria Padaria",
                "telefone": "11999990001",
                "email": "teste.agente.padaria@example.com",
                "documento": "52998224725",
            },
        )
        cliente_id = _id(cliente)
        self.ctx["cliente_teste"] = cliente_id
        if cliente_id:
            await self.hitl(
                "vendas",
                "salvar_cliente",
                {
                    "empresa_id": EMPRESA_ID,
                    "id": cliente_id,
                    "nome": f"{TAG} Maria Padaria Atualizada",
                    "telefone": "11999990002",
                    "email": "teste.agente.padaria@example.com",
                },
            )
            coment = await self.hitl(
                "vendas",
                "salvar_comentario_cliente",
                {"cliente_id": cliente_id, "texto": f"{TAG} cliente frequente do balcão"},
            )
            self.ctx["comentario_teste"] = _id(coment)

        # --- ambiente / mesa / comanda ---
        amb = await self.hitl(
            "vendas",
            "salvar_ambiente",
            {"empresa_id": EMPRESA_ID, "nome": f"{TAG} Salão Teste"},
        )
        amb_id = _id(amb)
        self.ctx["ambiente_teste"] = amb_id
        mesa = await self.hitl(
            "vendas",
            "salvar_mesa",
            {
                "empresa_id": EMPRESA_ID,
                "ambiente_id": amb_id,
                "nome": f"{TAG} Mesa 99",
                "lugares": 4,
            },
        )
        mesa_id = _id(mesa)
        self.ctx["mesa_teste"] = mesa_id

        # faixa com números altos para não colidir
        await self.hitl(
            "vendas",
            "criar_comandas_faixa",
            {"empresa_id": EMPRESA_ID, "inicial": 9000, "final": 9001},
        )
        await self.hitl(
            "vendas",
            "criar_mesas_faixa",
            {
                "empresa_id": EMPRESA_ID,
                "quantidade": 1,
                "lugares": 2,
                "ambiente_id": amb_id,
                "inicio": 900,
            },
        )

        # recarrega comanda 9000
        comandas = await self.read("vendas", "listar_comandas", {"empresa_ids": [EMPRESA_ID]})
        comanda_teste = None
        comanda_alt = None
        if isinstance(comandas, list):
            for c in comandas:
                if c.get("numero") == 9000:
                    comanda_teste = c
                if c.get("numero") == 9001:
                    comanda_alt = c
        self.ctx["comanda_teste"] = _id(comanda_teste)
        self.ctx["comanda_alt"] = _id(comanda_alt)

        if mesa_id and self.ctx["comanda_teste"]:
            await self.hitl(
                "vendas",
                "vincular_mesa_comanda",
                {"mesa_id": mesa_id, "comanda_id": self.ctx["comanda_teste"]},
            )

        # --- caixa: garantir aberto (seed exige caixa) ---
        caixa = self.ctx.get("caixa")
        if not caixa or not _id(caixa):
            await self.hitl("vendas", "abrir_caixa", {"empresa_id": EMPRESA_ID, "saldo_abertura": 100})
            self.ctx["caixa"] = await self.read("vendas", "obter_caixa", {"empresa_id": EMPRESA_ID})
        else:
            # movimento leve
            await self.hitl(
                "vendas",
                "lancar_movimento_caixa",
                {
                    "empresa_id": EMPRESA_ID,
                    "tipo": "suprimento",
                    "valor": 1.0,
                    "motivo": f"{TAG} suprimento teste",
                },
            )

        # --- pedido completo ---
        pedido = await self.hitl(
            "vendas",
            "abrir_pedido",
            {
                "empresa_id": EMPRESA_ID,
                "cliente_id": cliente_id,
                "mesa_id": mesa_id,
                "comanda_id": self.ctx.get("comanda_teste"),
                "origem": "agente",
                "chave": f"smoke-{uuid4()}",
            },
        )
        pedido_id = _id(pedido)
        self.ctx["pedido_teste"] = pedido_id

        if pedido_id and cliente_id:
            await self.hitl(
                "vendas",
                "definir_cliente_pedido",
                {"pedido_id": pedido_id, "cliente_id": cliente_id},
            )

        # segunda mesa livre para transferência
        mesas = await self.read("vendas", "listar_mesas", {"empresa_ids": [EMPRESA_ID]})
        outra_mesa = None
        if isinstance(mesas, list):
            for row in mesas:
                candidates = row.get("mesas") if isinstance(row, dict) else None
                if isinstance(candidates, list):
                    for m in candidates:
                        if m.get("id") != mesa_id and (m.get("situacao") or "") == "livre":
                            outra_mesa = m
                            break
                if outra_mesa:
                    break
        if pedido_id and outra_mesa:
            await self.hitl(
                "vendas",
                "transferir_pedido_mesa",
                {"pedido_id": pedido_id, "mesa_id": _id(outra_mesa)},
            )
            # volta
            if mesa_id:
                await self.hitl(
                    "vendas",
                    "transferir_pedido_mesa",
                    {"pedido_id": pedido_id, "mesa_id": mesa_id},
                )

        if pedido_id and self.ctx.get("comanda_teste"):
            await self.hitl(
                "vendas",
                "definir_comandas_pedido",
                {"pedido_id": pedido_id, "comanda_ids": [self.ctx["comanda_teste"]]},
            )
        if pedido_id and self.ctx.get("comanda_teste") and self.ctx.get("comanda_alt"):
            await self.hitl(
                "vendas",
                "transferir_pedido_comanda",
                {
                    "pedido_id": pedido_id,
                    "comanda_origem": self.ctx["comanda_teste"],
                    "comanda_destino": self.ctx["comanda_alt"],
                },
            )

        # item no pedido
        ped_item_id = None
        if pedido_id and item_id:
            ped = await self.hitl(
                "vendas",
                "adicionar_item_pedido",
                {
                    "pedido_id": pedido_id,
                    "item_id": item_id,
                    "quantidade": 2,
                    "observacao": f"{TAG} sem açúcar",
                },
            )
            # localizar item
            det = await self.read("vendas", "obter_pedido", {"pedido_id": pedido_id})
            if isinstance(det, dict):
                itens = det.get("itens") or []
                if itens:
                    ped_item_id = _id(itens[0])
                    self.ctx["pedido_item_teste"] = ped_item_id

        if ped_item_id:
            await self.hitl(
                "vendas",
                "alterar_item_pedido",
                {"item_id": ped_item_id, "quantidade": 3, "observacao": f"{TAG} qtd 3"},
            )

        if pedido_id:
            await self.hitl(
                "vendas",
                "aplicar_desconto",
                {"pedido_id": pedido_id, "valor": 1.0, "motivo": f"{TAG} cortesia"},
            )
            await self.hitl("vendas", "enviar_itens_preparo", {"pedido_id": pedido_id})

        # segundo pedido para mesclar
        pedido2 = await self.hitl(
            "vendas",
            "abrir_pedido",
            {
                "empresa_id": EMPRESA_ID,
                "cliente_id": cliente_id,
                "origem": "agente",
                "chave": f"smoke-merge-{uuid4()}",
            },
        )
        pedido2_id = _id(pedido2)
        if pedido_id and pedido2_id and item_id:
            await self.hitl(
                "vendas",
                "adicionar_item_pedido",
                {"pedido_id": pedido2_id, "item_id": item_id, "quantidade": 1},
            )
            await self.hitl(
                "vendas",
                "mesclar_pedidos",
                {"pedido_destino": pedido_id, "pedido_origem": pedido2_id},
            )

        # pagamento + estorno + concluir / cancelar
        pag_id = None
        if pedido_id:
            ped = await self.hitl(
                "vendas",
                "registrar_pagamento",
                {"pedido_id": pedido_id, "metodo": "dinheiro", "valor": 1.0, "troco": 0},
            )
            det = await self.read("vendas", "obter_pedido", {"pedido_id": pedido_id})
            if isinstance(det, dict):
                pags = det.get("pagamentos") or []
                if pags:
                    pag_id = _id(pags[0])
            if pag_id:
                await self.hitl(
                    "vendas",
                    "estornar_pagamento",
                    {"pagamento_id": pag_id, "motivo": f"{TAG} estorno"},
                )

        # remover item se ainda houver
        if ped_item_id:
            # após merge/alterações pode ter mudado; tenta
            await self.hitl("vendas", "remover_item_pedido", {"item_id": ped_item_id})

        # cancela pedido de teste (não concluir com saldo inconsistente)
        if pedido_id:
            await self.hitl(
                "vendas",
                "cancelar_pedido",
                {"pedido_id": pedido_id, "motivo": f"{TAG} encerramento suite"},
            )

        # pedido curto só para concluir
        ped_ok = await self.hitl(
            "vendas",
            "abrir_pedido",
            {"empresa_id": EMPRESA_ID, "origem": "agente", "chave": f"smoke-ok-{uuid4()}"},
        )
        ped_ok_id = _id(ped_ok)
        if ped_ok_id and item_id:
            await self.hitl(
                "vendas",
                "adicionar_item_pedido",
                {"pedido_id": ped_ok_id, "item_id": item_id, "quantidade": 1},
            )
            det = await self.read("vendas", "obter_pedido", {"pedido_id": ped_ok_id})
            total = float((det or {}).get("total") or (det or {}).get("subtotal") or 8)
            await self.hitl(
                "vendas",
                "registrar_pagamento",
                {"pedido_id": ped_ok_id, "metodo": "dinheiro", "valor": total, "troco": 0},
            )
            await self.hitl("vendas", "concluir_pedido", {"pedido_id": ped_ok_id})

        if mesa_id and self.ctx.get("comanda_teste"):
            await self.hitl(
                "vendas",
                "desvincular_mesa_comanda",
                {"mesa_id": mesa_id, "comanda_id": self.ctx["comanda_teste"]},
            )

        # config vendas: update leve e restaura
        cfg = self.ctx.get("cfg_vendas") or {}
        await self.hitl(
            "vendas",
            "salvar_config_vendas",
            {
                "empresa_id": EMPRESA_ID,
                "taxa": cfg.get("taxa_servico_percent", 0),
                "desconto_max": cfg.get("desconto_max_operador_percent", 5),
                "exige_caixa": True,
                "exige_caixa_pedido": True,
                "permite_sem_estoque": True,
                "permite_venda_sem_mesa_comanda": True,
                "permite_mesclar_pedidos": True,
                "ocupacao_demorada_minutos": cfg.get("ocupacao_demorada_minutos", 90),
            },
        )

        # conferir caixa (não fecha o caixa operacional do seed — evita derrubar PDV)
        caixa_id = _id(self.ctx.get("caixa")) or _id(
            await self.read("vendas", "obter_caixa", {"empresa_id": EMPRESA_ID})
        )
        if caixa_id:
            await self.hitl(
                "vendas",
                "conferir_caixa_pagamento",
                {"caixa_id": caixa_id, "metodo": "dinheiro", "valor": 0, "conferido": True},
            )
        # fechar_caixa: exercita pending+execute num caixa auxiliar só se houver saldo; skip seguro
        # Abrimos um cenário: se já existe caixa aberto do seed, NÃO fechamos (impacto operacional).
        # Marcamos como skipped controlado.
        self.log(
            "vendas",
            "fechar_caixa",
            "hitl",
            True,
            "skipped: preserva caixa aberto da Padaria (seed/PDV)",
            phase="skip",
        )

        # --- financeiro ---
        cfg_f = self.ctx.get("cfg_fin") or {}
        await self.hitl(
            "financeiro",
            "salvar_config_financeiro",
            {
                "empresa_id": EMPRESA_ID,
                "p_empresa_id": EMPRESA_ID,
                "p_debito_dias": cfg_f.get("debito_dias", 1),
                "p_credito_dias_parcela": cfg_f.get("credito_dias_parcela", 30),
                "p_taxa_debito_percent": cfg_f.get("taxa_debito_percent", 0),
                "p_taxa_credito_percent": cfg_f.get("taxa_credito_percent", 0),
            },
        )

        conta_f = await self.hitl(
            "financeiro",
            "salvar_conta_financeira",
            {
                "empresa_id": EMPRESA_ID,
                "nome": f"{TAG} Conta Teste",
                "tipo": "banco",
                "saldo_inicial": 0,
            },
        )
        conta_f_id = _id(conta_f)
        self.ctx["conta_fin_teste"] = conta_f_id

        cat_f = await self.hitl(
            "financeiro",
            "salvar_categoria_financeira",
            {
                "empresa_id": EMPRESA_ID,
                "nome": f"{TAG} Insumos Teste",
                "tipo": "cmv",
                "natureza": "cmv",
                "codigo": "9.99",
            },
        )
        # payload catalog uses tipo/pai — FE uses natureza. Fix via direct p_ if needed.
        cat_f_id = _id(cat_f)
        self.ctx["cat_fin_teste"] = cat_f_id

        await self.hitl(
            "financeiro",
            "aplicar_categorias_sugeridas",
            {"empresa_id": EMPRESA_ID},
        )

        venc = (date.today() + timedelta(days=7)).isoformat()
        tit_r = await self.hitl(
            "financeiro",
            "salvar_titulo_receber",
            {
                "empresa_id": EMPRESA_ID,
                "valor": 25.5,
                "vencimento": venc,
                "descricao": f"{TAG} receber encomenda",
                "cliente_id": cliente_id,
                "categoria_id": _id(self.ctx.get("cat_fin")) or cat_f_id,
            },
        )
        tit_r_id = _id(tit_r)
        conta_liq = _id(self.ctx.get("conta_fin")) or conta_f_id
        liq_r = None
        if tit_r_id and conta_liq:
            liq_r = await self.hitl(
                "financeiro",
                "liquidar_titulo_receber",
                {
                    "id": tit_r_id,
                    "valor": 25.5,
                    "conta_id": conta_liq,
                    "forma": "pix",
                    "data": date.today().isoformat(),
                },
            )
        liq_r_id = None
        if isinstance(liq_r, dict):
            liqs = liq_r.get("liquidacoes") or liq_r.get("liquidações") or []
            if isinstance(liqs, list) and liqs:
                liq_r_id = _id(liqs[-1])
            liq_r_id = liq_r_id or liq_r.get("liquidacao_id") or _id(liq_r)
        if liq_r_id:
            await self.hitl("financeiro", "estornar_liquidacao_receber", {"liquidacao_id": liq_r_id})
        if tit_r_id:
            await self.hitl("financeiro", "cancelar_titulo_receber", {"id": tit_r_id})

        tit_p = await self.hitl(
            "financeiro",
            "salvar_titulo_pagar",
            {
                "empresa_id": EMPRESA_ID,
                "valor": 40.0,
                "vencimento": venc,
                "descricao": f"{TAG} pagar farinha",
                "fornecedor_nome": "Moinho Teste Agente",
                "categoria_id": _id(self.ctx.get("cat_fin")) or cat_f_id,
            },
        )
        tit_p_id = _id(tit_p)
        liq_p = None
        if tit_p_id and conta_liq:
            liq_p = await self.hitl(
                "financeiro",
                "liquidar_titulo_pagar",
                {
                    "id": tit_p_id,
                    "valor": 40.0,
                    "conta_id": conta_liq,
                    "forma": "pix",
                    "data": date.today().isoformat(),
                },
            )
        liq_p_id = None
        if isinstance(liq_p, dict):
            liqs = liq_p.get("liquidacoes") or []
            if isinstance(liqs, list) and liqs:
                liq_p_id = _id(liqs[-1])
            liq_p_id = liq_p_id or liq_p.get("liquidacao_id") or _id(liq_p)
        if liq_p_id:
            await self.hitl("financeiro", "estornar_liquidacao_pagar", {"liquidacao_id": liq_p_id})
        if tit_p_id:
            await self.hitl("financeiro", "cancelar_titulo_pagar", {"id": tit_p_id})

        # soft deletes dos artefatos de teste
        if self.ctx.get("comentario_teste"):
            await self.hitl("vendas", "excluir_comentario_cliente", {"id": self.ctx["comentario_teste"]})
        if cliente_id:
            await self.hitl("vendas", "excluir_cliente", {"id": cliente_id})
        if item_id and item_id == self.ctx.get("item_teste"):
            await self.hitl("vendas", "excluir_item_catalogo", {"id": item_id})
        if cat_id:
            await self.hitl("vendas", "excluir_categoria_catalogo", {"id": cat_id})
        if self.ctx.get("comanda_teste"):
            await self.hitl("vendas", "excluir_comanda", {"id": self.ctx["comanda_teste"]})
        if self.ctx.get("comanda_alt"):
            await self.hitl("vendas", "excluir_comanda", {"id": self.ctx["comanda_alt"]})
        if mesa_id:
            await self.hitl("vendas", "excluir_mesa", {"id": mesa_id})
        if amb_id:
            await self.hitl("vendas", "excluir_ambiente", {"id": amb_id})
        if cat_f_id:
            await self.hitl("financeiro", "excluir_categoria_financeira", {"id": cat_f_id})
        if conta_f_id:
            await self.hitl("financeiro", "excluir_conta_financeira", {"id": conta_f_id})

    def summary(self) -> dict[str, Any]:
        def agg(rows: list[dict[str, Any]]) -> dict[str, Any]:
            ok = sum(1 for r in rows if r["ok"])
            fail = sum(1 for r in rows if not r["ok"])
            return {"total": len(rows), "ok": ok, "fail": fail}

        by_tool: dict[str, list[dict[str, Any]]] = {}
        for r in self.rows:
            by_tool.setdefault(f"{r['domain']}:{r['tool']}", []).append(r)

        tools_ok = []
        tools_fail = []
        for key, rs in sorted(by_tool.items()):
            # tool ok se todas as phases críticas ok (exceto skip)
            critical = [x for x in rs if x["phase"] != "skip"]
            if not critical:
                tools_ok.append(key)
                continue
            if all(x["ok"] for x in critical):
                tools_ok.append(key)
            else:
                tools_fail.append(
                    {
                        "tool": key,
                        "fails": [x for x in critical if not x["ok"]],
                    }
                )

        catalog_v = {t["name"]: t["kind"] for t in self.VENDAS}
        catalog_f = {t["name"]: t["kind"] for t in self.FIN}
        covered = {r["tool"] for r in self.rows}
        missing_v = sorted(set(catalog_v) - covered)
        missing_f = sorted(set(catalog_f) - covered)

        return {
            "empresa": {"id": EMPRESA_ID, "cnpj": "87.598.798/7654-34", "nome": "Padaria"},
            "tag": TAG,
            "catalog": {
                "vendas": len(catalog_v),
                "financeiro": len(catalog_f),
                "total": len(catalog_v) + len(catalog_f),
            },
            "steps": agg(self.rows),
            "tools": {
                "ok": len(tools_ok),
                "fail": len(tools_fail),
                "covered": len(covered),
                "missing_vendas": missing_v,
                "missing_financeiro": missing_f,
            },
            "failures": tools_fail,
            "ok_tools": tools_ok,
        }


async def main() -> None:
    import sys

    sys.path.insert(0, str(ROOT))
    env = dotenv_values(ROOT / ".env")
    token = mint_token(env["SUPABASE_JWT_SECRET"])
    suite = Suite(token)
    await suite.ensure_empresa()
    await suite.bootstrap_context()
    await suite.run_all_reads()
    await suite.scenario_mutations()
    summary = suite.summary()
    out = ROOT / "scripts" / "smoke_tools_padaria_result.json"
    out.write_text(json.dumps({"summary": summary, "rows": suite.rows}, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n==== RESUMO ====")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"\nDetalhes: {out}")


if __name__ == "__main__":
    asyncio.run(main())
