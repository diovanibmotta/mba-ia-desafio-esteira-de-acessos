"""Executa o workflow pelo Runner e traduz o resultado para o contrato da API."""

import uuid
from typing import Any

from google.adk.apps import App
from google.adk.runners import Runner
from google.adk.sessions.sqlite_session_service import SqliteSessionService
from google.adk.workflow.utils._workflow_hitl_utils import (
    REQUEST_INPUT_FUNCTION_CALL_NAME,
    create_request_input_response,
)
from google.genai import types

from esteira import store
from esteira.config import CAMINHO_SESSOES
from esteira.plugin import PluginAuditoria
from esteira.workflow import esteira_wf

APP = "esteira"
USUARIO = "rh"

CAMINHO_SESSOES.parent.mkdir(parents=True, exist_ok=True)
_sessoes = SqliteSessionService(str(CAMINHO_SESSOES))
_runner = Runner(app=App(name=APP, root_agent=esteira_wf, plugins=[PluginAuditoria()]), session_service=_sessoes)


async def _executar(pedido_id: str, mensagem: types.Content) -> None:
    """Roda até concluir ou até parar numa pendência humana; grava o desfecho no store."""
    pendencia: dict[str, Any] | None = None
    try:
        async for evento in _runner.run_async(user_id=USUARIO, session_id=pedido_id, new_message=mensagem):
            for chamada in evento.get_function_calls():
                if chamada.name == REQUEST_INPUT_FUNCTION_CALL_NAME:
                    payload = (chamada.args or {}).get("payload") or {}
                    pendencia = {"id": chamada.id, **payload}
    except Exception as erro:  # nó esgotou as tentativas ou erro inesperado
        store.trilha_add(pedido_id, "falhou", erro=f"{type(erro).__name__}: {erro}")
        store.atualizar(pedido_id, situacao="falhou", pendencia=None)
        return
    if pendencia is not None:
        store.atualizar(pedido_id, situacao="aguardando_resposta", pendencia=pendencia)
    elif store.obter(pedido_id)["situacao"] != "concluido":
        store.trilha_add(pedido_id, "falhou", erro="o fluxo terminou sem concluir")
        store.atualizar(pedido_id, situacao="falhou", pendencia=None)


def visao(pedido_id: str) -> dict[str, Any] | None:
    p = store.obter(pedido_id)
    if p is None:
        return None
    return {
        "pedido_id": p["id"],
        "situacao": p["situacao"],
        "pendencia": p["pendencia"],
        "pedido": p["pedido"],
        "acessos": {"criados": p["criados"], "revogados": p["revogados"]},
    }


async def abrir(texto: str) -> str:
    pedido_id = str(uuid.uuid4())
    store.criar(pedido_id)
    await _sessoes.create_session(app_name=APP, user_id=USUARIO, session_id=pedido_id)
    await _executar(pedido_id, types.Content(role="user", parts=[types.Part(text=texto)]))
    return pedido_id


async def responder(pedido_id: str, pendencia: dict[str, Any], resposta: dict[str, Any]) -> None:
    # A pendência sai do store antes de retomar: uma segunda resposta igual já encontra 409.
    store.atualizar(pedido_id, situacao="em_andamento", pendencia=None)
    parte = create_request_input_response(pendencia["id"], resposta)
    await _executar(pedido_id, types.Content(role="user", parts=[parte]))
