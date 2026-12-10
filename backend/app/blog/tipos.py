"""Contrato de dados da automação do blog (tabelas `blog_videos` e `blog_guias`).

Número ausente é `None`, nunca zero e nunca estimado.
Estados do guia:
  proposto → transcrevendo → pesquisando → esbocando → esboco → redigindo → revisao → publicado
  (ou agendado → publicado; descartado; erro). Ajuste volta de esboco → esbocando e de revisao → redigindo.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields, replace
from typing import Any

ESTADOS_FINAIS = ("publicado", "descartado")
AUTOMATICOS = ("transcrevendo", "pesquisando", "esbocando", "redigindo")


class _Base:
    def copiar(self, **kw):
        return replace(self, **kw)

    def para_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def de_dict(cls, d: dict | None):
        if d is None:
            return None
        nomes = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in nomes})


@dataclass
class Video(_Base):
    id: str
    rede: str                      # instagram | youtube | tiktok
    id_rede: str
    url: str
    titulo: str | None = None
    legenda: str = ""
    publicado_em: str | None = None
    duracao_s: float | None = None
    thumbnail_url: str | None = None
    media_url: str | None = None   # Instagram: expira em horas
    views: int | None = None
    curtidas: int | None = None
    comentarios: int | None = None
    saves: int | None = None
    shares: int | None = None
    tema: str | None = None
    transcricao: str | None = None
    segmentos: list | None = None
    transcrito_em: str | None = None
    coletado_em: str | None = None
    # Avaliação do Gemini (avaliacao.py): o vídeo ensina algo que vale um guia? Afiliado/produto/promoção não.
    tipo_conteudo: str | None = None
    valor_blog: int | None = None
    avaliacao: str | None = None
    # O vídeo assistido pelo Gemini (Rafael, 10/12/2026): de que assunto ele trata e o que aparece na imagem.
    assunto: str | None = None
    leitura: str | None = None


@dataclass
class Briefing(_Base):
    palavra_chave: str
    intencao: str
    titulo: str
    perguntas: list[str]
    esboco: str


@dataclass
class Rascunho(_Base):
    titulo: str
    handle: str
    title_tag: str
    description_tag: str
    resumo_html: str
    corpo_html: str
    tags: list[str]
    produtos: list[str]
    alt_imagem: str


@dataclass
class Guia(_Base):
    id: str
    tema: str
    tipo: str                      # novo | atualizacao | em_alta | receita | video (post de um vídeo só)
    estado: str
    videos: list[str]
    criado_em: str
    atualizado_em: str
    briefing: Briefing | None = None
    rascunho: Rascunho | None = None
    pesquisa: str | None = None
    ajustes: list[str] = field(default_factory=list)
    artigo_id: str | None = None
    artigo_url: str | None = None
    admin_url: str | None = None
    publicar_em: str | None = None
    publicado_em: str | None = None
    youtube_ok: list[str] = field(default_factory=list)
    erro: str | None = None
    # Em alta e receita: o assunto (a notícia, o nome da receita) e as fontes da web.
    assunto: str | None = None
    fontes: list[str] = field(default_factory=list)

    @classmethod
    def de_dict(cls, d: dict | None):
        if d is None:
            return None
        g = super().de_dict(d)
        g.briefing = Briefing.de_dict(d.get("briefing")) if isinstance(d.get("briefing"), dict) else d.get("briefing")
        g.rascunho = Rascunho.de_dict(d.get("rascunho")) if isinstance(d.get("rascunho"), dict) else d.get("rascunho")
        g.ajustes = list(d.get("ajustes") or [])
        g.youtube_ok = list(d.get("youtube_ok") or [])
        g.videos = list(d.get("videos") or [])
        g.fontes = list(d.get("fontes") or [])
        return g


@dataclass
class Proposta:
    tema: str
    tipo: str
    videos: list[str]
    guia_id: str | None = None
    assunto: str | None = None
    fontes: list[str] = field(default_factory=list)


@dataclass
class Resultado:
    ok: bool
    texto: str
    extra: dict[str, Any] = field(default_factory=dict)
