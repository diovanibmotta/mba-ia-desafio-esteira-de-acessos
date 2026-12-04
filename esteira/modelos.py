from typing import Literal

from pydantic import BaseModel, Field


class PedidoExtraido(BaseModel):
    """Saída estruturada do agente que lê o texto do RH."""

    tipo: Literal["admissao", "desligamento", "indefinido"] = Field(
        description="admissao, desligamento ou indefinido quando o texto não deixa claro."
    )
    pessoa: str | None = Field(None, description="Nome completo da pessoa, como escrito no pedido.")
    time: str | None = Field(None, description="Time citado, como o RH escreveu. Nulo se não foi citado.")
    cargo: str | None = Field(None, description="Id do cargo do diretório; se o texto citar um cargo que não existe lá, o texto citado.")
    nivel: str | None = Field(None, description="junior, pleno ou senior; se o texto citar outro nível, o texto citado.")
