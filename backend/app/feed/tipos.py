"""Post de feed e trabalho para o estúdio (PC). Puro."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields

# recebido: o estúdio enviou e a prévia ainda não saiu; revisao: prévia no WhatsApp esperando o Rafael;
# ajuste: ele pediu mudança e o estúdio ainda não devolveu; aprovado: decisão registrada com a publicação desligada;
# agendado: sai sozinho na hora marcada (com FEED_PUBLICAR=true); publicando: o pedido está na Meta, e quem está
# aqui nunca é publicado de novo; publicado: no ar, com o link.
ESTADOS = ("recebido", "revisao", "ajuste", "aprovado", "agendado", "publicando", "publicado", "descartado", "erro")
FINAIS = ("aprovado", "descartado", "publicado")
ACEITA_REENVIO = ("recebido", "revisao", "ajuste", "erro")


@dataclass
class Post:
    id: str
    titulo: str
    tipo: str = ""
    linha: str = "consumo"          # consumo | empresas
    estado: str = "recebido"
    legenda: str = ""
    laminas: list[str] = field(default_factory=list)   # caminhos no armazenamento, na ordem (PNG, a prévia)
    laminas_jpg: list[str] = field(default_factory=list)   # os JPEGs que vão para o Instagram, na mesma ordem
    prancha: str = ""
    capa: str = ""
    laudo: dict = field(default_factory=dict)
    versao: int = 1
    agendado_para: str | None = None
    permalink: str | None = None    # link do post no Instagram, depois de publicado
    publicado_em: str | None = None
    midia_id: str | None = None     # id da mídia no Instagram
    erro: str | None = None
    # Resultado de 48 h: as métricas da Meta pelo nome dela (reach, shares, follows, profile_visits...).
    resultado: dict | None = None
    medido_em: str | None = None
    medicao_tentativas: int = 0
    medicao_proxima: str | None = None  # depois de uma leitura que falhou, quando tentar de novo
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
    post: str | None                # id do post no ajuste; None no pedido de post novo
    tipo: str                       # ajuste | criar
    texto: str                      # o ajuste pedido, ou o pedido inteiro do post novo (pode trazer link)
    estado: str = "pendente"        # pendente -> em_andamento -> feito | erro
    criado_em: str = ""
    feito_em: str | None = None
    erro: str | None = None         # o motivo, quando o estúdio não conseguiu
    # O que o estúdio gastou neste trabalho, somando as sessões: motor, modelo, usd, tokens_entrada, tokens_saida,
    # buscas, voltas, segundos, sessoes. O custo de um post é a soma dos trabalhos que apontam para ele.
    custo: dict | None = None
    # A referência do "faz um desse" (app/feed/referencia.py). Enquanto ela espera o PC ou os prints, o estúdio não pega o trabalho.
    referencia: dict | None = None

    def para_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def de_dict(cls, d: dict) -> "Trabalho":
        nomes = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in nomes})
