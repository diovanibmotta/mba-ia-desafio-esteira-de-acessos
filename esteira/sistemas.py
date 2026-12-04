"""Cliente dos sistemas da Nimbus (e-mail, GitHub, chat, nuvem).

Garantia 3 (cada acesso uma vez só): toda operação é *reconciliada*. Antes de escrever,
lê o estado real do sistema (leituras nunca falham de propósito) e só escreve o que falta.
Assim, um `grava_e_falha` (efeito aplicado, resposta 504) vira "já existe" na tentativa
seguinte, em vez de criar de novo. O chat ainda recebe `Idempotency-Key` estável.
Quem repete a tentativa é o `RetryConfig` do nó (ver workflow.py).
"""

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from esteira import store
from esteira.config import URL_SISTEMAS


class ErroSistema(Exception):
    """Sistema respondeu com falha (5xx, timeout ou status inesperado). Vale repetir."""


class _Chamador:
    def __init__(self, pedido_id: str, sistema: str) -> None:
        self.pedido_id = pedido_id
        self.sistema = sistema

    async def chamar(
        self, metodo: str, caminho: str, aceitos: set[int], *, recurso: str, json: Any = None,
        cabecalhos: dict[str, str] | None = None, params: dict[str, str] | None = None,
    ) -> httpx.Response:
        inicio = time.perf_counter()
        status: int | str
        try:
            async with httpx.AsyncClient(base_url=URL_SISTEMAS, timeout=30) as cliente:
                resp = await cliente.request(metodo, caminho, json=json, headers=cabecalhos, params=params)
            status = resp.status_code
        except httpx.HTTPError as erro:
            resp, status = None, f"erro_de_rede:{type(erro).__name__}"
        resultado = "ok" if resp is not None and resp.status_code in aceitos else "falha"
        store.trilha_add(
            self.pedido_id, "chamada_sistema", sistema=self.sistema, metodo=metodo, caminho=caminho,
            recurso=recurso, status=status, resultado=resultado,
            duracao_ms=round((time.perf_counter() - inicio) * 1000),
        )
        if resultado == "falha":
            raise ErroSistema(f"{self.sistema} {metodo} {caminho} -> {status}")
        return resp


def _marcar(pedido_id: str, lista: str, sistema: str, recurso: str) -> None:
    store.registrar_acesso(pedido_id, lista, f"{sistema}:{recurso}")


async def _todos(tarefas: list[Awaitable[None]]) -> None:
    """Roda todas as tarefas do sistema; se alguma falhar, levanta depois de todas terminarem."""
    resultados = await asyncio.gather(*tarefas, return_exceptions=True)
    falhas = [r for r in resultados if isinstance(r, BaseException)]
    if falhas:
        raise ErroSistema("; ".join(str(f) for f in falhas))


# ---- e-mail ----------------------------------------------------------------------------

async def email_criar(pid: str, email: str) -> None:
    c = _Chamador(pid, "email")
    contas = (await c.chamar("GET", "/email/contas", {200}, recurso=email)).json()["contas"]
    if email not in contas:
        await c.chamar("POST", "/email/contas", {201, 409}, recurso=email, json={"email": email})
    _marcar(pid, "criados", "email", email)


async def email_revogar(pid: str, email: str) -> None:
    c = _Chamador(pid, "email")
    contas = (await c.chamar("GET", "/email/contas", {200}, recurso=email)).json()["contas"]
    if email in contas:
        _marcar(pid, "revogados", "email", email)
        await c.chamar("DELETE", f"/email/contas/{email}", {204, 404}, recurso=email)


# ---- GitHub ----------------------------------------------------------------------------

async def _github_criar(pid: str, email: str, time_: str) -> None:
    c = _Chamador(pid, "github")
    membros = (await c.chamar("GET", f"/github/times/{time_}/membros", {200}, recurso=time_)).json()["membros"]
    if email not in membros:
        await c.chamar("PUT", f"/github/times/{time_}/membros/{email}", {200}, recurso=time_)
    _marcar(pid, "criados", "github", time_)


async def _github_revogar(pid: str, email: str, time_: str) -> None:
    c = _Chamador(pid, "github")
    membros = (await c.chamar("GET", f"/github/times/{time_}/membros", {200}, recurso=time_)).json()["membros"]
    if email in membros:
        _marcar(pid, "revogados", "github", time_)
        await c.chamar("DELETE", f"/github/times/{time_}/membros/{email}", {204}, recurso=time_)


# ---- chat ------------------------------------------------------------------------------

async def _chat_criar(pid: str, email: str, canal: str) -> None:
    c = _Chamador(pid, "chat")
    regs = (await c.chamar("GET", f"/chat/canais/{canal}/membros", {200}, recurso=canal)).json()["registros"]
    if not any(r["email"] == email for r in regs):
        await c.chamar(
            "POST", f"/chat/canais/{canal}/membros", {200, 201}, recurso=canal, json={"email": email},
            cabecalhos={"Idempotency-Key": f"{pid}:{canal}:{email}"},
        )
    _marcar(pid, "criados", "chat", canal)


async def _chat_revogar(pid: str, email: str, canal: str) -> None:
    c = _Chamador(pid, "chat")
    regs = (await c.chamar("GET", f"/chat/canais/{canal}/membros", {200}, recurso=canal)).json()["registros"]
    if any(r["email"] == email for r in regs):
        _marcar(pid, "revogados", "chat", canal)
        await c.chamar("DELETE", f"/chat/canais/{canal}/membros/{email}", {204}, recurso=canal)


# ---- nuvem -----------------------------------------------------------------------------

async def _papeis_da_pessoa(c: _Chamador, email: str) -> list[dict[str, Any]]:
    resp = await c.chamar("GET", "/nuvem/papeis", {200}, recurso=email, params={"email": email})
    return resp.json()["atribuicoes"]


async def _nuvem_criar(pid: str, email: str, papel: str) -> None:
    c = _Chamador(pid, "nuvem")
    if not any(a["papel"] == papel for a in await _papeis_da_pessoa(c, email)):
        await c.chamar("POST", "/nuvem/papeis", {201}, recurso=papel, json={"email": email, "papel": papel})
    _marcar(pid, "criados", "nuvem", papel)


async def _nuvem_revogar(pid: str, email: str, atribuicao: dict[str, Any]) -> None:
    c = _Chamador(pid, "nuvem")
    # Revogações marcam antes do DELETE: se ele gravar e responder erro, a tentativa seguinte já não
    # vê o acesso na listagem. Se a remoção nunca concluir, o pedido termina como "falhou".
    _marcar(pid, "revogados", "nuvem", atribuicao["papel"])
    await c.chamar("DELETE", f"/nuvem/papeis/{atribuicao['id']}", {204, 404}, recurso=atribuicao["papel"])


# ---- operações por sistema (uma tentativa; o nó repete até concluir) -------------------

async def provisionar(pid: str, sistema: str, email: str, itens: list[Any]) -> None:
    fabrica: dict[str, Callable[[Any], Awaitable[None]]] = {
        "email": lambda _: email_criar(pid, email),
        "github": lambda t: _github_criar(pid, email, t),
        "chat": lambda canal: _chat_criar(pid, email, canal),
        "nuvem": lambda papel: _nuvem_criar(pid, email, papel),
    }
    await _todos([fabrica[sistema](i) for i in itens])


async def revogar(pid: str, sistema: str, email: str, escopo: dict[str, list[str]]) -> None:
    if sistema == "email":
        await email_revogar(pid, email)
    elif sistema == "github":
        await _todos([_github_revogar(pid, email, t) for t in escopo["github"]])
    elif sistema == "chat":
        await _todos([_chat_revogar(pid, email, c) for c in escopo["chat"]])
    else:  # nuvem: tudo que a pessoa tem, mesmo papel fora da política
        c = _Chamador(pid, "nuvem")
        await _todos([_nuvem_revogar(pid, email, a) for a in await _papeis_da_pessoa(c, email)])
