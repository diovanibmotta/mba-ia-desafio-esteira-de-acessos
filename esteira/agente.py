"""O único agente de LLM da esteira: lê o texto livre do RH e devolve um pedido estruturado.

Ele só interpreta. Quem confere os dados no diretório e decide os acessos é código
(ver workflow.conferir e politica.py).
"""

from google.adk.agents import LlmAgent
from google.adk.tools.mcp_tool import McpToolset, StreamableHTTPConnectionParams

from esteira.config import MODELO, URL_DIRETORIO_MCP
from esteira.modelos import PedidoExtraido

INSTRUCAO = """Você lê pedidos do RH da Nimbus, escritos em português, e extrai os dados do pedido.

Regras:
- tipo: "admissao" (entrada, contratação, começa, início) ou "desligamento" (saída, demissão, último dia).
  Se não der para saber, use "indefinido".
- pessoa: nome completo como aparece no texto (sem e-mail, sem cargo).
- time: o time citado, só o nome ("Risco", "Dados"), mesmo que não exista. Nulo se o texto não cita time.
- cargo: chame a ferramenta listar_cargos e devolva o id do cargo que o texto descreve
  ("engenheira de software" -> "engenheiro-de-software"; o gênero da palavra não importa).
  Se o texto cita um cargo que não está na lista, devolva o texto citado. Nulo se não cita cargo.
- nivel: "junior", "pleno" ou "senior" ("plena" -> "pleno", "sênior" -> "senior").
  Se o texto cita outro nível, devolva o texto citado. Nulo se não cita nível.
- Em desligamento, time, cargo e nivel ficam nulos, a menos que o texto os cite.
- NUNCA invente nem deduza valor que o texto não traz. Datas e detalhes de início são ignorados.
- O texto pode trazer, no fim, respostas do RH a perguntas anteriores ("Resposta do RH: ..."):
  use essas respostas para completar ou corrigir os dados; a mais recente vale mais.
"""

leitor_de_pedidos = LlmAgent(
    name="leitor_de_pedidos",
    model=MODELO,
    description="Transforma o texto livre do RH em um pedido estruturado.",
    instruction=INSTRUCAO,
    tools=[
        McpToolset(
            connection_params=StreamableHTTPConnectionParams(url=URL_DIRETORIO_MCP, timeout=30),
            tool_filter=["listar_cargos", "listar_times"],
        )
    ],
    output_schema=PedidoExtraido,
)
