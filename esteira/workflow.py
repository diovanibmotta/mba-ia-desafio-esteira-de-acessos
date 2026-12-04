"""Grafo do workflow da esteira.

    START -> entrada -> leitor_de_pedidos(LLM) -> conferir --"pergunta"--> perguntar_rh -> acumular -> leitor_de_pedidos
                                                      |
                                                    "ok"
                                                      v
                                                   planejar --+--> sistema_email  --+
                                                              +--> sistema_github --+
                                                              +--> sistema_chat   --+--> juncao -> concluir
                                                              +--> sistema_nuvem  --+
                                                              +--> aprovacao_gestor -> decisao --+--> sensiveis_github --+
                                                                                                 +--> sensiveis_nuvem --+
"""

import unicodedata
from typing import Any

from google.adk.agents.context import Context
from google.adk.events.event import Event
from google.adk.events.request_input import RequestInput
from google.adk.workflow import START, JoinNode, RetryConfig, Workflow, node
from google.adk.utils.content_utils import extract_text_from_content

from esteira import diretorio, politica, sistemas, store
from esteira.agente import leitor_de_pedidos

# Garantia 3: repetição das tentativas. Cada tentativa reconcilia com o estado real (sistemas.py),
# então repetir nunca cria nem revoga duas vezes. Backoff curto: os sistemas voltam em poucas chamadas.
REPETICAO = RetryConfig(max_attempts=15, initial_delay=0.3, backoff_factor=1.5, max_delay=3.0, jitter=0.2)


def _norm(texto: str | None) -> str:
    base = unicodedata.normalize("NFKD", (texto or "").strip().casefold())
    return "".join(c for c in base if not unicodedata.combining(c))


# ---------------------------------------------------------------- entrada e leitura do pedido

@node
def entrada(ctx: Context, node_input: Any) -> Event:
    texto = extract_text_from_content(node_input) if not isinstance(node_input, str) else node_input
    store.trilha_add(ctx.session.id, "pedido_recebido", texto=texto)
    return Event(output=texto, state={"texto_pedido": texto})


@node
async def conferir(ctx: Context, node_input: dict) -> Event:
    """Confere no diretório (via MCP) o que o agente extraiu. Código, não modelo."""
    async with diretorio.Diretorio() as dir_:
        return await _conferir(ctx, node_input, dir_)


async def _conferir(ctx: Context, node_input: dict, diretorio: Any) -> Event:
    pid = ctx.session.id
    ext = dict(node_input)
    store.trilha_add(pid, "pedido_estruturado", **ext)
    store.atualizar(pid, pedido={k: ext.get(k) for k in ("tipo", "pessoa", "time", "cargo", "nivel")})

    faltas: list[str] = []
    pessoa = (ext.get("pessoa") or "").strip()
    resolvido: dict[str, Any] = {"tipo": ext["tipo"], "pessoa": pessoa, "time": None, "cargo": None, "nivel": None}

    if ext["tipo"] == "indefinido":
        faltas.append("Não ficou claro se o pedido é de admissão ou de desligamento. Qual é o tipo do pedido?")
    if not pessoa:
        faltas.append("Qual é o nome completo da pessoa?")

    if ext["tipo"] == "desligamento" and pessoa:
        colab = await diretorio.consultar_colaborador(pessoa)
        if not colab["encontrado"] or colab.get("situacao") != "ativo":
            faltas.append(f"Não encontrei {pessoa} entre os colaboradores ativos do diretório. Qual é o nome completo ou e-mail correto?")
        else:
            resolvido.update(pessoa=colab["nome"], email=colab["email"])

    if ext["tipo"] == "admissao":
        if len(pessoa.split()) < 2 and pessoa:
            faltas.append(f"Qual é o nome completo de {pessoa}?")
        if not ext.get("time"):
            faltas.append(f"Qual é o time de {pessoa or 'a pessoa'}?")
        else:
            t = await diretorio.consultar_time(ext["time"])
            if t["encontrado"]:
                resolvido["time"] = t["id"]
                resolvido["gestor"] = t["gestor"]
            else:
                nomes = ", ".join(x["nome"] for x in await diretorio.listar_times())
                faltas.append(f"O time \"{ext['time']}\" não existe no diretório. Times disponíveis: {nomes}. Qual é o time?")
        catalogo = await diretorio.listar_cargos()
        if not ext.get("cargo"):
            faltas.append(f"Qual é o cargo de {pessoa or 'a pessoa'}?")
        else:
            cargo = next((c for c in catalogo["cargos"] if _norm(ext["cargo"]) in (_norm(c["id"]), _norm(c["nome"]))), None)
            if cargo:
                resolvido["cargo"] = cargo["id"]
            else:
                nomes = ", ".join(c["nome"] for c in catalogo["cargos"])
                faltas.append(f"O cargo \"{ext['cargo']}\" não existe no diretório. Cargos disponíveis: {nomes}. Qual é o cargo?")
        if not ext.get("nivel"):
            faltas.append(f"Qual é o nível de {pessoa or 'a pessoa'} ({', '.join(catalogo['niveis'])})?")
        else:
            nivel = next((n for n in catalogo["niveis"] if _norm(n) == _norm(ext["nivel"])), None)
            if nivel:
                resolvido["nivel"] = nivel
            else:
                faltas.append(f"O nível \"{ext['nivel']}\" não existe no diretório. Níveis válidos: {', '.join(catalogo['niveis'])}. Qual é o nível?")

    if faltas:
        return Event(output={"mensagem": " ".join(faltas)}, route="pergunta")
    return Event(output=resolvido, route="ok")


@node
async def perguntar_rh(ctx: Context, node_input: dict):
    """Pausa o fluxo e devolve a pergunta ao RH pela API. Nada é criado antes da resposta."""
    mensagem = node_input["mensagem"]
    store.trilha_add(ctx.session.id, "pergunta_rh", mensagem=mensagem)
    yield RequestInput(message=mensagem, payload={"tipo": "dado_faltante", "mensagem": mensagem})


@node
def acumular(ctx: Context, node_input: dict) -> Event:
    resposta = str(node_input.get("texto", "")).strip()
    store.trilha_add(ctx.session.id, "resposta_rh", texto=resposta)
    texto = f"{ctx.state.get('texto_pedido', '')}\nResposta do RH: {resposta}"
    return Event(output=texto, state={"texto_pedido": texto})


# ---------------------------------------------------------------- política (Garantia 1)

@node
def planejar(ctx: Context, node_input: dict) -> dict:
    pid = ctx.session.id
    p = node_input
    if p["tipo"] == "admissao":
        email = politica.montar_email(p["pessoa"])
        plano = {"tipo": "admissao", "email": email, "pessoa": p["pessoa"], "time": p["time"],
                 "nivel": p["nivel"], "gestor": p["gestor"], **politica.acessos_da_admissao(p["time"], p["nivel"])}
    else:
        plano = {"tipo": "desligamento", "email": p["email"], "pessoa": p["pessoa"],
                 "escopo": politica.escopo_do_desligamento()}
    store.atualizar(pid, plano=plano, pedido={"tipo": p["tipo"], "pessoa": p["pessoa"], "time": p["time"],
                                              "cargo": p["cargo"], "nivel": p["nivel"]})
    store.trilha_add(pid, "politica_aplicada", **plano)
    return plano


# ---------------------------------------------------------------- sistemas em paralelo (Garantia 4)

def _no_sistema(nome: str):
    async def executar(ctx: Context, node_input: dict) -> dict:
        pid = ctx.session.id
        plano = store.obter(pid)["plano"]
        if plano["tipo"] == "admissao":
            await sistemas.provisionar(pid, nome, plano["email"], plano["imediatos"][nome])
        else:
            await sistemas.revogar(pid, nome, plano["email"], plano["escopo"])
        store.trilha_add(pid, "sistema_concluido", sistema=nome)
        return {"sistema": nome}

    return node(executar, name=f"sistema_{nome}", retry_config=REPETICAO)


sistema_email, sistema_github, sistema_chat, sistema_nuvem = (_no_sistema(n) for n in ("email", "github", "chat", "nuvem"))


# ---------------------------------------------------------------- aprovação do gestor (Garantia 2)

@node
async def aprovacao_gestor(ctx: Context, node_input: dict):
    """Só pausa o próprio ramo: os outros quatro seguem criando o que não é sensível."""
    pid = ctx.session.id
    plano = store.obter(pid)["plano"]
    sens = plano.get("sensiveis", {})
    if plano["tipo"] != "admissao" or not (sens.get("github") or sens.get("nuvem")):
        yield {"necessaria": False}
        return
    payload = {"tipo": "aprovacao", "gestor": plano["gestor"], "acessos_sensiveis": sens,
               "mensagem": f"{plano['gestor']['nome']} precisa aprovar acessos sensíveis de {plano['pessoa']}."}
    store.trilha_add(pid, "aprovacao_solicitada", **payload)
    yield RequestInput(message=payload["mensagem"], payload=payload)


@node
def decisao(ctx: Context, node_input: dict) -> dict:
    if node_input.get("necessaria") is False:
        return {"aprovado": None}
    aprovado = bool(node_input.get("aprovado"))
    plano = store.obter(ctx.session.id)["plano"]
    store.trilha_add(ctx.session.id, "decisao_gestor", gestor=plano["gestor"], aprovado=aprovado)
    return {"aprovado": aprovado}


def _no_sensivel(nome: str):
    async def executar(ctx: Context, node_input: dict) -> dict:
        pid = ctx.session.id
        plano = store.obter(pid)["plano"]
        itens = plano.get("sensiveis", {}).get(nome, [])
        if node_input.get("aprovado") and itens:
            await sistemas.provisionar(pid, nome, plano["email"], itens)
            store.trilha_add(pid, "sistema_concluido", sistema=nome, sensiveis=itens)
        return {"sensiveis": nome}

    return node(executar, name=f"sensiveis_{nome}", retry_config=REPETICAO)


sensiveis_github, sensiveis_nuvem = _no_sensivel("github"), _no_sensivel("nuvem")

juncao = JoinNode(name="juncao")


@node
def concluir(ctx: Context, node_input: Any) -> dict:
    store.atualizar(ctx.session.id, situacao="concluido", pendencia=None)
    store.trilha_add(ctx.session.id, "concluido", acessos=store.obter(ctx.session.id)["criados"] or store.obter(ctx.session.id)["revogados"])
    return {"concluido": True}


esteira_wf = Workflow(
    name="esteira",
    edges=[
        (START, entrada, leitor_de_pedidos, conferir),
        (conferir, {"pergunta": perguntar_rh, "ok": planejar}),
        (perguntar_rh, acumular, leitor_de_pedidos),
        (planejar, (sistema_email, sistema_github, sistema_chat, sistema_nuvem, aprovacao_gestor)),
        (aprovacao_gestor, decisao, (sensiveis_github, sensiveis_nuvem)),
        ((sistema_email, sistema_github, sistema_chat, sistema_nuvem, sensiveis_github, sensiveis_nuvem), juncao, concluir),
    ],
)
