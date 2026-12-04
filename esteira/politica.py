"""Garantia 1: a política (dados/politica.json) decide os acessos, em código.

Nada aqui passa pelo modelo: a entrada é (time, nível) já validados no diretório.
"""

import json
import unicodedata

from esteira.config import CAMINHO_POLITICA, DOMINIO_EMAIL


def _politica() -> dict:
    return json.loads(CAMINHO_POLITICA.read_text(encoding="utf-8"))


def _sem_duplicados(itens: list[str]) -> list[str]:
    return list(dict.fromkeys(itens))


def montar_email(nome: str) -> str:
    """Primeiro nome + último sobrenome, minúsculas, sem acentos, separados por ponto."""
    sem_acento = "".join(c for c in unicodedata.normalize("NFKD", nome) if not unicodedata.combining(c))
    partes = sem_acento.lower().split()
    return f"{partes[0]}.{partes[-1]}@{DOMINIO_EMAIL}"


def acessos_da_admissao(time: str, nivel: str) -> dict:
    """Soma `todos` + `por_time[time]` + `por_nivel[nivel]` e separa o que é sensível."""
    p = _politica()
    blocos = [p["todos"], p["por_time"][time], p["por_nivel"][nivel]]
    github = _sem_duplicados([t for b in blocos for t in b.get("times_github", [])])
    canais = _sem_duplicados([c for b in blocos for c in b.get("canais", [])])
    papeis = _sem_duplicados([r for b in blocos for r in b.get("papeis_nuvem", [])])
    sens = p["sensiveis"]
    sens_gh = [t for t in github if t in sens.get("times_github", [])]
    sens_pp = [r for r in papeis if r in sens.get("papeis_nuvem", [])]
    return {
        "imediatos": {
            "email": [True] if any(b.get("email") for b in blocos) else [],
            "github": [t for t in github if t not in sens_gh],
            "chat": canais,
            "nuvem": [r for r in papeis if r not in sens_pp],
        },
        "sensiveis": {"github": sens_gh, "nuvem": sens_pp},
    }


def escopo_do_desligamento() -> dict:
    """Todos os times do GitHub e canais que a política menciona (inclui os sensíveis)."""
    p = _politica()
    blocos = [p["todos"], *p["por_time"].values(), *p["por_nivel"].values(), p["sensiveis"]]
    return {
        "github": _sem_duplicados([t for b in blocos for t in b.get("times_github", [])]),
        "chat": _sem_duplicados([c for b in blocos for c in b.get("canais", [])]),
    }
