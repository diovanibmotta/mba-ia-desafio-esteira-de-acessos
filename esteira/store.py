"""Persistência dos pedidos e da trilha de auditoria (SQLite, sobrevive a reinício)."""

import json
import sqlite3
import threading
from datetime import datetime
from typing import Any

from esteira.config import CAMINHO_BANCO

_trava = threading.RLock()
_conn: sqlite3.Connection | None = None


def _db() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        CAMINHO_BANCO.parent.mkdir(parents=True, exist_ok=True)
        _conn = sqlite3.connect(CAMINHO_BANCO, check_same_thread=False, isolation_level=None)
        _conn.row_factory = sqlite3.Row
        _conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS pedidos (
              id TEXT PRIMARY KEY, situacao TEXT NOT NULL, pendencia TEXT, pedido TEXT,
              plano TEXT, criados TEXT NOT NULL DEFAULT '[]', revogados TEXT NOT NULL DEFAULT '[]');
            CREATE TABLE IF NOT EXISTS trilha (
              n INTEGER PRIMARY KEY AUTOINCREMENT, pedido_id TEXT NOT NULL,
              horario TEXT NOT NULL, etapa TEXT NOT NULL, detalhe TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS trilha_pedido ON trilha(pedido_id);
            """
        )
    return _conn


def criar(pedido_id: str) -> None:
    with _trava:
        _db().execute("INSERT INTO pedidos (id, situacao) VALUES (?, 'em_andamento')", (pedido_id,))


def obter(pedido_id: str) -> dict[str, Any] | None:
    with _trava:
        linha = _db().execute("SELECT * FROM pedidos WHERE id = ?", (pedido_id,)).fetchone()
    if linha is None:
        return None
    r = dict(linha)
    for campo in ("pendencia", "pedido", "plano", "criados", "revogados"):
        r[campo] = json.loads(r[campo]) if r[campo] else None
    return r


def atualizar(pedido_id: str, **campos: Any) -> None:
    with _trava:
        valores = [json.dumps(v, ensure_ascii=False) if k != "situacao" else v for k, v in campos.items()]
        sets = ", ".join(f"{k} = ?" for k in campos)
        _db().execute(f"UPDATE pedidos SET {sets} WHERE id = ?", (*valores, pedido_id))


def registrar_acesso(pedido_id: str, lista: str, item: str) -> None:
    """Acrescenta `item` em `criados` ou `revogados` (sem repetir)."""
    with _trava:
        atual = obter(pedido_id)[lista]
        if item not in atual:
            atualizar(pedido_id, **{lista: [*atual, item]})


def trilha_add(pedido_id: str, etapa: str, **detalhe: Any) -> None:
    horario = datetime.now().astimezone().isoformat(timespec="milliseconds")
    with _trava:
        _db().execute(
            "INSERT INTO trilha (pedido_id, horario, etapa, detalhe) VALUES (?, ?, ?, ?)",
            (pedido_id, horario, etapa, json.dumps(detalhe, ensure_ascii=False, default=str)),
        )


def trilha(pedido_id: str) -> list[dict[str, Any]]:
    with _trava:
        linhas = _db().execute("SELECT * FROM trilha WHERE pedido_id = ? ORDER BY n", (pedido_id,)).fetchall()
    return [{"horario": l["horario"], "etapa": l["etapa"], "detalhe": json.loads(l["detalhe"])} for l in linhas]
