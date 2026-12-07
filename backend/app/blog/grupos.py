"""O mesmo vídeo postado em redes diferentes é UM conteúdo só (caso real de 06/12/2026: "Fruta verde não é café
ruim. É café cedo…" saiu como Reel e como TikTok e entrou em duas propostas).

Dois vídeos são o mesmo conteúdo quando são de redes diferentes, a legenda é parecida (sem hashtag, menção, link e
emoji), a data de postagem fica a até DIAS_MAX dias e a duração, quando as duas são conhecidas, bate (o Instagram não
dá duração). Um grupo tem no máximo um vídeo por rede. O grupo é calculado na hora a partir de `blog_videos`, sem
coluna nova: é determinístico e não precisa de migração.

Uso: a seleção conta o grupo uma vez e soma as métricas; avaliação e transcrição são feitas uma vez e copiadas para os
irmãos; o guia mostra um vídeo por grupo, o do YouTube se houver, senão o da rede com mais views.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from difflib import SequenceMatcher

from app.blog.tipos import Video

DIAS_MAX = 7
MIN_CARACTERES = 20       # legenda menor que isso ("café coado") não identifica um vídeo
MIN_PREFIXO = 30          # legenda curta de uma rede que é o começo da outra (descrição do YouTube com mais texto)
CABECA = 120              # mesmo começo, fim diferente (cada rede com a sua chamada)
SEMELHANCA = 0.85
SEMELHANCA_CABECA = 0.9


def normalizar(texto: str | None) -> str:
    t = re.sub(r"https?://\S+|www\.\S+", " ", texto or "")
    t = re.sub(r"[#@][\w.]+", " ", t)
    t = "".join(c if unicodedata.category(c)[0] in "LN" else " " for c in unicodedata.normalize("NFC", t.lower()))
    return " ".join(t.split())


def _textos(v: Video) -> list[str]:
    return [t for t in (normalizar(v.legenda), normalizar(v.titulo)) if len(t) >= MIN_CARACTERES]


def _parecidos(a: str, b: str) -> bool:
    curto, longo = sorted((a, b), key=len)
    if len(curto) >= MIN_PREFIXO and longo.startswith(curto):
        return True
    if min(len(a), len(b)) >= CABECA and SequenceMatcher(None, a[:CABECA], b[:CABECA]).ratio() >= SEMELHANCA_CABECA:
        return True
    return SequenceMatcher(None, a, b).ratio() >= SEMELHANCA


def _dt(s: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None
    except ValueError:
        return None


def mesmo_conteudo(a: Video, b: Video) -> bool:
    if a.rede == b.rede:
        return False
    da, db = _dt(a.publicado_em), _dt(b.publicado_em)
    if da and db and abs((da - db).total_seconds()) > DIAS_MAX * 86400:
        return False
    if a.duracao_s is not None and b.duracao_s is not None:
        if abs(a.duracao_s - b.duracao_s) > max(3.0, 0.15 * max(a.duracao_s, b.duracao_s)):
            return False
    return any(_parecidos(x, y) for x in _textos(a) for y in _textos(b))


def grupos(videos: list[Video]) -> list[list[Video]]:
    """Grupos na ordem em que aparecem. Cada vídeo entra no primeiro grupo sem a sua rede que tenha um irmão dele."""
    r: list[list[int]] = []
    for i in sorted(range(len(videos)), key=lambda i: (videos[i].publicado_em or "", i)):  # do mais antigo: estável
        v = videos[i]
        alvo = next((g for g in r if all(videos[j].rede != v.rede for j in g) and any(mesmo_conteudo(v, videos[j]) for j in g)), None)
        if alvo is None:
            r.append([i])
        else:
            alvo.append(i)
    # na ordem da lista recebida (pelo 1º membro), e os membros também
    return [[videos[j] for j in sorted(g)] for g in sorted(r, key=min)]


def agrupar(videos: list[Video]) -> dict[str, str]:
    """id do vídeo → chave do grupo (o id do primeiro vídeo publicado do grupo)."""
    r = {}
    for g in grupos(videos):
        chave = min(g, key=lambda x: (x.publicado_em or "", x.id)).id
        r.update({x.id: chave for x in g})
    return r


def representante(g: list[Video]) -> Video:
    """O vídeo que aparece no guia: o do YouTube se houver, senão o da rede com mais views."""
    yt = [x for x in g if x.rede == "youtube"]
    return max(yt or g, key=lambda x: x.views or 0)


def irmaos(v: Video, videos: list[Video]) -> list[Video]:
    g = agrupar(videos)
    chave = g.get(v.id)
    return [x for x in videos if x.id != v.id and chave is not None and g.get(x.id) == chave]
