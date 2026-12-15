"""Post de feed e trabalho para o estúdio (PC). Puro."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields

# recebido: o estúdio enviou e a prévia ainda não saiu; revisao: prévia no WhatsApp esperando o Rafael;
# ajuste: ele pediu mudança e o estúdio ainda não devolveu; aprovado/agendado: decisão registrada (fatia 1 não publica).
ESTADOS = ("recebido", "revisao", "ajuste", "aprovado", "agendado", "descartado", "erro")
FINAIS = ("aprovado", "descartado")
ACEITA_REENVIO = ("recebido", "revisao", "ajuste", "erro")


@dataclass
class Post:
    id: str
    titulo: str
    tipo: str = ""
    linha: str = "consumo"          # consumo | empresas
    estado: str = "recebido"
    legenda: str = ""
    laminas: list[str] = field(default_factory=list)   # caminhos no armazenamento, na ordem
    prancha: str = ""
    capa: str = ""
    laudo: dict = field(default_factory=dict)
    versao: int = 1
    agendado_para: str | None = None
    erro: str | None = None
    criado_em: str = ""
    atualizado_em: str = ""

    def para_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def de_dict(cls, d: dict) -> "Post":
        nomes = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in nomes})


@dataclass
class Trabalho:
    id: str
    post: str
    tipo: str                       # ajuste
    texto: str
    estado: str = "pendente"        # pendente | feito
    criado_em: str = ""
    feito_em: str | None = None

    def para_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def de_dict(cls, d: dict) -> "Trabalho":
        nomes = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in nomes})
