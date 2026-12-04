"""Cliente MCP do diretório da Nimbus. É o único caminho até os dados do diretório."""

import json
from contextlib import AsyncExitStack
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from esteira.config import URL_DIRETORIO_MCP


class Diretorio:
    """Uma sessão MCP reaproveitada em várias consultas (abrir sessão custa ~1 s no Windows)."""

    async def __aenter__(self) -> "Diretorio":
        self._pilha = AsyncExitStack()
        leitura, escrita, _ = await self._pilha.enter_async_context(streamablehttp_client(URL_DIRETORIO_MCP))
        self._sessao = await self._pilha.enter_async_context(ClientSession(leitura, escrita))
        await self._sessao.initialize()
        return self

    async def __aexit__(self, *_: Any) -> None:
        await self._pilha.aclose()

    async def _chamar(self, ferramenta: str, argumentos: dict[str, Any]) -> dict[str, Any]:
        resposta = await self._sessao.call_tool(ferramenta, argumentos)
        if resposta.structuredContent is not None:
            return resposta.structuredContent
        return json.loads(resposta.content[0].text)

    async def consultar_time(self, nome_ou_id: str) -> dict[str, Any]:
        return await self._chamar("consultar_time", {"nome_ou_id": nome_ou_id})

    async def listar_times(self) -> list[dict[str, Any]]:
        return (await self._chamar("listar_times", {}))["times"]

    async def listar_cargos(self) -> dict[str, Any]:
        return await self._chamar("listar_cargos", {})

    async def consultar_colaborador(self, nome_ou_email: str) -> dict[str, Any]:
        return await self._chamar("consultar_colaborador", {"nome_ou_email": nome_ou_email})
