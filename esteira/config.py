"""Configuração lida do ambiente (.env). Nenhum segredo é versionado."""

import os
from pathlib import Path

from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parent.parent
load_dotenv(RAIZ / ".env")

URL_SISTEMAS = os.getenv("NIMBUS_SISTEMAS_URL", "http://localhost:8100")
URL_DIRETORIO_MCP = os.getenv("NIMBUS_DIRETORIO_URL", "http://localhost:8765/mcp")
MODELO = os.getenv("MODELO_AGENTE", "gemini-3.5-flash-lite")
CAMINHO_POLITICA = RAIZ / "dados" / "politica.json"
CAMINHO_BANCO = Path(os.getenv("ESTEIRA_BANCO", RAIZ / "var" / "esteira.db"))
CAMINHO_SESSOES = Path(os.getenv("ESTEIRA_SESSOES", RAIZ / "var" / "sessoes.db"))
PORTA_API = int(os.getenv("ESTEIRA_PORTA", "8000"))
DOMINIO_EMAIL = "nimbus.dev"
