"""API HTTP da esteira (contrato do enunciado)."""

from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from esteira import servico, store
from esteira.config import PORTA_API

app = FastAPI(title="Esteira de acessos da Nimbus")


class NovoPedido(BaseModel):
    texto: str = Field(min_length=1)


class Resposta(BaseModel):
    pendencia_id: str
    resposta: dict[str, Any]


def _ou_404(pedido_id: str) -> dict[str, Any]:
    v = servico.visao(pedido_id)
    if v is None:
        raise HTTPException(404, "pedido não encontrado")
    return v


@app.post("/pedidos", status_code=201)
async def abrir_pedido(corpo: NovoPedido) -> dict[str, Any]:
    pedido_id = await servico.abrir(corpo.texto)
    return servico.visao(pedido_id)


@app.get("/pedidos/{pedido_id}")
async def consultar_pedido(pedido_id: str) -> dict[str, Any]:
    return _ou_404(pedido_id)


@app.post("/pedidos/{pedido_id}/respostas")
async def responder_pendencia(pedido_id: str, corpo: Resposta) -> dict[str, Any]:
    atual = _ou_404(pedido_id)
    pendencia = atual["pendencia"]
    if pendencia is None or pendencia["id"] != corpo.pendencia_id:
        raise HTTPException(409, "não existe pendência com esse id nesse pedido")
    if pendencia["tipo"] == "aprovacao":
        if not isinstance(corpo.resposta.get("aprovado"), bool):
            raise HTTPException(422, 'a resposta de aprovação é {"aprovado": true|false}')
    elif not isinstance(corpo.resposta.get("texto"), str) or not corpo.resposta["texto"].strip():
        raise HTTPException(422, 'a resposta de dado faltante é {"texto": "..."}')
    await servico.responder(pedido_id, pendencia, corpo.resposta)
    return servico.visao(pedido_id)


@app.get("/pedidos/{pedido_id}/trilha")
async def consultar_trilha(pedido_id: str) -> list[dict[str, Any]]:
    _ou_404(pedido_id)
    return store.trilha(pedido_id)


def main() -> None:
    uvicorn.run(app, host="127.0.0.1", port=PORTA_API)
