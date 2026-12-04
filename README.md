# Esteira de acessos da Nimbus

Um pedido do RH em texto livre vira exatamente os acessos previstos na política, criados uma única vez, com aprovação do gestor para o que é sensível. Construído com Google ADK 2.2.0 (workflow em grafo), MCP e FastAPI.

> O modelo lê o pedido, a política decide o acesso e o código garante que ele aconteça uma vez só.

## Arquitetura

```
START → entrada → leitor_de_pedidos (LLM + MCP) → conferir ──"pergunta"──→ perguntar_rh → acumular ─┐
                          ▲                          │                      (RequestInput)          │
                          └──────────────────────────┼──────────────────────────────────────────────┘
                                                   "ok"
                                                     ▼
                                                  planejar ──┬→ sistema_email  ──────────────────────────┐
                                                 (política)  ├→ sistema_github ──────────────────────────┤
                                                             ├→ sistema_chat   ──────────────────────────┼→ juncao → concluir
                                                             ├→ sistema_nuvem  ──────────────────────────┤
                                                             └→ aprovacao_gestor → decisao ─┬→ sensiveis_github ─┤
                                                                (RequestInput)              └→ sensiveis_nuvem ──┘
```

Código: [esteira/workflow.py](esteira/workflow.py) (grafo e nós), [esteira/agente.py](esteira/agente.py) (agente), [esteira/politica.py](esteira/politica.py), [esteira/sistemas.py](esteira/sistemas.py), [esteira/api.py](esteira/api.py), [esteira/servico.py](esteira/servico.py).

| Nó | Tipo | O que faz e por quê |
|---|---|---|
| `entrada` | código | Guarda o texto original (estado + trilha). |
| `leitor_de_pedidos` | **agente** (`LlmAgent`, `output_schema=PedidoExtraido`, `McpToolset`) | Único ponto com modelo. Só extrai tipo, pessoa, time, cargo e nível. Consulta `listar_cargos` pelo MCP para devolver o *id* do cargo. Não decide acesso. |
| `conferir` | código + MCP | Confere time, cargo, nível (e a pessoa, no desligamento) no diretório pelo servidor MCP. Falta ou valor inexistente → rota `"pergunta"`. Conferir em código tira do modelo a decisão de "isto existe?". |
| `perguntar_rh` | `RequestInput` | Pausa o fluxo com a pergunta ao RH; nada foi criado até aqui. |
| `acumular` | código | Junta a resposta do RH ao texto e volta ao agente. O ciclo é permitido porque a aresta que sai de `conferir` é condicional. |
| `planejar` | código | Aplica a política (`politica.py`) e grava o plano. Para desligamento, grava o escopo de revogação. |
| `sistema_email/github/chat/nuvem` | código, 4 ramos paralelos | Provisionam (ou revogam) o que não é sensível. Cada um com `RetryConfig`. |
| `aprovacao_gestor` | `RequestInput` | Se há acesso sensível, pausa **só este ramo** e pede decisão do gestor do time. Sem sensível, passa direto. |
| `decisao` | código | Registra a decisão do gestor na trilha. |
| `sensiveis_github/nuvem` | código, paralelos | Criam os sensíveis só se `aprovado == true`. Recusa → no-op, pedido conclui sem erro. |
| `juncao` | `JoinNode` | Espera os seis ramos. |
| `concluir` | código | Marca o pedido como concluído. |

Fora do grafo: `PluginAuditoria` ([esteira/plugin.py](esteira/plugin.py)) registra na trilha cada ferramenta MCP que o agente chama; `store.py` persiste pedidos e trilha em SQLite; as sessões do ADK ficam em `SqliteSessionService`, por isso uma pendência sobrevive a reinício.

### API

`POST /pedidos`, `GET /pedidos/{id}`, `POST /pedidos/{id}/respostas`, `GET /pedidos/{id}/trilha`, exatamente como no enunciado. A pendência de aprovação traz `gestor` (`id`, `nome`, `email`) e `acessos_sensiveis` (`github`, `nuvem`). Resposta repetida ou com `pendencia_id` errado → `409`.

## Garantias

### 1. Quem decide acesso é a política
- [esteira/politica.py `acessos_da_admissao`](esteira/politica.py#L27): soma `todos` + `por_time[time]` + `por_nivel[nivel]` de `dados/politica.json` e separa os `sensiveis`. [`escopo_do_desligamento`](esteira/politica.py#L48) lista todos os times do GitHub e canais da política.
- Chamada de dentro do nó `planejar` ([workflow.py](esteira/workflow.py)). A entrada é `(time, nível)` **já validados no diretório** por `conferir`. O modelo nunca vê a política nem produz uma lista de acessos; o e-mail também é montado em código (`montar_email`).

### 2. Nada sensível sem o gestor
- [`aprovacao_gestor`](esteira/workflow.py#L169) emite `RequestInput` com o gestor do time (vindo do diretório) e os acessos sensíveis. Só `sensiveis_*` provisiona, e só com `aprovado == true`.
- O ADK pausa apenas o ramo que espera; os quatro sistemas seguem e criam o não sensível.
- A retomada usa o `function_response` do `RequestInput` (`create_request_input_response`) em [servico.py `responder`](esteira/servico.py). Pedido e sessão estão em SQLite: reiniciar a API não perde a pendência. [api.py](esteira/api.py#L46) devolve `409` para pendência inexistente/já respondida (a pendência sai do banco antes de retomar).

### 3. Cada acesso acontece uma vez só
- **Reconciliar antes de escrever** ([sistemas.py](esteira/sistemas.py)): cada operação lê o estado real (leituras não falham) e só escreve o que falta. Um `grava_e_falha` (efeito aplicado, resposta 504) aparece como "já existe" na tentativa seguinte, então nunca vira duplicado. Nuvem, sem chave de idempotência, é protegida por essa leitura ([`_nuvem_criar`](esteira/sistemas.py#L131)); e-mail trata `409` como sucesso; GitHub é idempotente; chat envia ainda `Idempotency-Key` estável `pedido:canal:email` ([linha 109](esteira/sistemas.py#L109)).
- **Repetição** ([workflow.py `REPETICAO`](esteira/workflow.py#L29)): `RetryConfig` do ADK (15 tentativas, backoff exponencial) em cada nó de sistema. O nó roda todas as operações, junta as falhas e levanta erro, e o ADK reexecuta o nó inteiro, que reconcilia de novo. Para o desligamento isso significa "insistir até concluir".
- Se esgotar, o pedido termina `falhou`, com a causa na trilha.

### 4. Quatro sistemas em paralelo
- Em [workflow.py](esteira/workflow.py#L218), `planejar` faz fan-out para `sistema_email/github/chat/nuvem` (e `aprovacao_gestor`) e `JoinNode("juncao")` espera todos antes de `concluir`. Dentro de cada sistema, os itens (canais, papéis) também rodam concorrentes com `asyncio.gather` ([`_todos`](esteira/sistemas.py)). No `GET /admin/registro`, chamadas de sistemas diferentes têm intervalos sobrepostos.

### 5. Desligamento não deixa sobra
- `planejar` grava o escopo (todos os times/canais da política, inclusive sensíveis); [`revogar`](esteira/sistemas.py#L156) remove a pessoa de cada um **se estiver lá**, e na nuvem remove **todas** as atribuições listadas para o e-mail. As chamadas usam o e-mail daquela pessoa, então ninguém mais é tocado. Mesma `REPETICAO` e reconciliação.

### Trilha de auditoria
`store.trilha_add` grava em SQLite (`var/esteira.db`) as etapas `pedido_recebido`, `pedido_estruturado`, `consulta_diretorio`, `pergunta_rh`, `resposta_rh`, `politica_aplicada`, `aprovacao_solicitada`, `decisao_gestor`, `chamada_sistema` (sistema, método, caminho, status, resultado, duração), `sistema_concluido`, `concluido`/`falhou`. Os nós de código escrevem a maior parte porque a saída de um agente não chega ao plugin como saída de nó; por isso o pedido estruturado é gravado em `conferir`, que recebe a saída do agente.

### Limitações do framework encontradas
- Saída de agente não passa por callbacks de nó do plugin → trilha do pedido estruturado feita em `conferir`.
- Um nó cujo `RequestInput` é respondido completa com a **resposta como saída** (não reexecuta, com `rerun_on_resume=False`), por isso `decisao` e `acumular` recebem `{"aprovado": ...}` e `{"texto": ...}` como `node_input`.
- `JoinNode` espera *todas* as arestas de entrada; por isso o desligamento também passa por `aprovacao_gestor` (que não pede nada) e `sensiveis_*` (no-op), em vez de ter um grafo separado.
- `RetryConfig` reexecuta o nó do início, então as operações precisam ser idempotentes: daí a reconciliação.
- Retomar um pedido com `Runner.run_async` exige enviar um `function_response` com o `id` do `RequestInput` (helper `create_request_input_response`).

## Como rodar

**Pré-requisitos:** Python 3.12+, [uv](https://docs.astral.sh/uv/) e uma chave do Google AI Studio.

```powershell
copy .env.example .env      # preencha GOOGLE_API_KEY
uv sync
```

Variáveis do `.env`: `GOOGLE_API_KEY` (obrigatória), `MODELO_AGENTE` (padrão `gemini-3.5-flash-lite`), e opcionais `NIMBUS_SISTEMAS_URL`, `NIMBUS_DIRETORIO_URL`, `ESTEIRA_PORTA`. A cota gratuita é diária e por modelo: use um modelo para desenvolver e outro para validar.

Em três terminais, a partir da raiz do projeto:

```powershell
uv run nimbus-sistemas     # http://localhost:8100
uv run nimbus-diretorio    # http://localhost:8765/mcp
uv run python -m esteira   # API em http://localhost:8000
```

Exemplo:

```powershell
curl.exe -X POST http://localhost:8000/pedidos -H "Content-Type: application/json" -d "{\"texto\": \"Admissão da Carla Mendes, engenheira de software plena no time de Risco.\"}"
uv run nimbus-verificar --pessoa carla.mendes@nimbus.dev --time risco --cargo engenheiro-de-software --nivel pleno
```

Os dados da API ficam em `var/` (ignorado pelo Git). Para começar do zero, apague `var/esteira.db` e `var/sessoes.db` e chame `POST http://localhost:8100/admin/reset`.
