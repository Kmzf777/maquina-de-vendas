"""A referência do "faz um desse" (16/12/2026): o post de referência chega ao estúdio como IMAGENS.

O estúdio da VPS não tem navegador logado, e o Instagram pede login para mostrar um post. Então quem lê o post é:
 - o leitor do PC do Rafael (um Chrome em perfil próprio, com login feito por ele), que pergunta à API o que há para
   ler (`GET /referencias`) e devolve as lâminas e a legenda (`POST /trabalhos/{id}/referencia`); ou
 - o próprio Rafael, mandando os prints pelo WhatsApp, quando o PC está desligado, não responde ou não conseguiu.

O que fica em `Trabalho.referencia`:
  link             o post de referência, limpo (None quando ele só mandou prints)
  estado           esperando_pc | esperando_prints | pronta   (o estúdio só pega o trabalho com `pronta`)
  origem           pc | prints
  arquivos         caminhos no bucket, na ordem: referencias/<trabalho>/01.jpg ...
  midias           prints do WhatsApp ainda por baixar ({media, mime, em}); quem baixa é o robô
  legenda, autor   o texto e a conta do post de referência (só pelo PC)
  pedida_em, prints_desde, ultimo_print_em, pc_tentou, avisar_pronta
"""
from __future__ import annotations

import json
import re
from datetime import datetime

from app.feed.tipos import Trabalho
from app.feed.trabalhos import ErroTrabalho, por_aviso
from app.feed.whatsapp import msg_pede_prints, msg_referencia_do_pc

CHAVE_PRINTS = "feed:prints"            # lista Redis: prints do dono que ainda não entraram num trabalho
CHAVE_LEITOR = "feed:leitor:visto"      # a última vez que o leitor do PC perguntou o que há para ler
CHAVE_AVISO = "feed:prints:avisado"     # já disse "recebi N prints, o que faço?" para este lote
TTL_LEITOR_S = 90                       # o leitor pergunta a cada 20 s; passou disso, o PC conta como desligado
ESPERA_PC_S = 180                       # o PC estava ligado mas não devolveu a referência: pede os prints
SILENCIO_S = 40                         # sem print novo por este tempo, o lote acabou
VALIDADE_PRINT_S = 30 * 60              # print solto mais velho que isso não entra em pedido nenhum
ESPERA_PRINTS_S = 2 * 3600              # pedido que ficou sem os prints: vira erro avisado
VALIDADE_REUSO_S = 24 * 3600            # "igual o do print" sem print novo: vale a referência do pedido anterior, até um dia
MAX_IMAGENS = 20
LIMITE_LEGENDA = 3000
ESPERANDO = ("esperando_pc", "esperando_prints")
EXTENSAO = {"image/jpeg": "jpg", "image/jpg": "jpg", "image/png": "png", "image/webp": "webp"}
_NOME = re.compile(r"\d{2}\.(jpg|jpeg|png|webp)")
_LINK = re.compile(r"(?<![\w./-])(?:https?://)?(?:www\.)?instagram\.com/(?:[\w.]+/)?(p|reels?|tv)/([\w-]+)", re.I)


def link_do_instagram(texto: str | None) -> str | None:
    """O primeiro link de post do Instagram no texto, sem parâmetros (`https://www.instagram.com/p/<código>/`)."""
    m = _LINK.search(texto or "")
    if not m:
        return None
    tipo = m.group(1).lower()
    return f"https://www.instagram.com/{'reel' if tipo == 'reels' else tipo}/{m.group(2)}/"


def esperando(t: Trabalho) -> bool:
    """O trabalho ainda não pode ir para o estúdio: falta a referência."""
    return t.estado == "pendente" and (t.referencia or {}).get("estado") in ESPERANDO


def passou(iso: str | None, agora: datetime) -> float:
    """Segundos desde `iso`; data ausente ou ilegível conta como muito tempo."""
    try:
        return (agora - datetime.fromisoformat(iso)).total_seconds()
    except (TypeError, ValueError):
        return float("inf")


def _texto(x):
    return x.decode() if isinstance(x, bytes) else x


# ── o leitor do PC ──

async def bater_ponto(redis, agora: datetime) -> None:
    await redis.set(CHAVE_LEITOR, agora.isoformat(), ex=TTL_LEITOR_S * 10)


async def leitor_ligado(redis, agora: datetime) -> bool:
    return passou(_texto(await redis.get(CHAVE_LEITOR)), agora) <= TTL_LEITOR_S


def para_o_pc(trabalhos: list[Trabalho]) -> list[dict]:
    """O que o leitor do PC tem para abrir: link sem imagem nenhuma ainda, e que ele não tentou."""
    out = []
    for t in sorted(trabalhos, key=lambda t: t.criado_em):
        r = t.referencia or {}
        if esperando(t) and r.get("link") and not r.get("arquivos") and not r.get("midias") and not r.get("pc_tentou"):
            out.append({"trabalho": t.id, "link": r["link"]})
    return out


async def receber_do_pc(repo, redis, trabalho_id: str, meta: dict, arquivos: dict[str, bytes], agora: datetime) -> Trabalho:
    """O leitor do PC devolveu as lâminas (`arquivos`: 01.jpg, 02.jpg...) ou disse por que não conseguiu (`meta.erro`)."""
    t = next((x for x in await repo.trabalhos() if x.id == trabalho_id), None)
    if not t:
        raise ErroTrabalho(404, "nao_encontrado", f"o trabalho {trabalho_id} não existe")
    ref = dict(t.referencia or {})
    if not esperando(t) or ref.get("arquivos") or ref.get("midias"):
        raise ErroTrabalho(409, "estado", f"o trabalho {trabalho_id} não está esperando referência")
    erro = " ".join(str(meta.get("erro") or "").split())[:200]
    if erro:
        ref.update(estado="esperando_prints", pc_tentou=True, prints_desde=agora.isoformat(), avisar_pronta=True)
        t.referencia = ref
        await repo.gravar_trabalho(t)
        ponto = "" if erro[-1] in ".!?" else "."
        await por_aviso(redis, msg_pede_prints(f"O seu PC abriu o link de referência, mas não conseguiu ler: {erro}{ponto}"))
        return t
    nomes = sorted(n for n, dados in arquivos.items() if dados)
    if not nomes:
        raise ErroTrabalho(422, "validacao", "mande as lâminas (01.jpg, 02.jpg...) ou o campo erro em meta")
    ruins = [n for n in nomes if not _NOME.fullmatch(n)]
    if ruins:
        raise ErroTrabalho(422, "validacao", f"nome de arquivo inválido: {', '.join(ruins)[:120]}; use 01.jpg, 02.jpg...")
    if len(nomes) > MAX_IMAGENS:
        raise ErroTrabalho(422, "validacao", f"imagens demais: {len(nomes)}; o limite é {MAX_IMAGENS}")
    caminhos = [f"referencias/{t.id}/{n}" for n in nomes]
    for caminho, n in zip(caminhos, nomes):
        await repo.guardar_arquivo(caminho, arquivos[n])
    ref.update(estado="pronta", origem="pc", arquivos=caminhos, legenda=str(meta.get("legenda") or "").strip()[:LIMITE_LEGENDA],
               autor=str(meta.get("autor") or "").strip()[:60])
    t.referencia = ref
    await repo.gravar_trabalho(t)
    await por_aviso(redis, msg_referencia_do_pc(len(caminhos)))
    return t


# ── os prints do WhatsApp ──

async def guardar_print(redis, media: str, mime: str | None, agora: datetime) -> None:
    await redis.rpush(CHAVE_PRINTS, json.dumps({"media": media, "mime": mime, "em": agora.isoformat()}))
    await redis.delete(CHAVE_AVISO)


async def prints_guardados(redis, agora: datetime) -> list[dict]:
    itens = [json.loads(_texto(x)) for x in await redis.lrange(CHAVE_PRINTS, 0, -1)]
    return [p for p in itens if passou(p.get("em"), agora) <= VALIDADE_PRINT_S]


async def tirar_prints(redis, agora: datetime) -> list[dict]:
    """Os prints soltos ainda válidos; a lista fica vazia (o que venceu é descartado junto)."""
    validos = await prints_guardados(redis, agora)
    await redis.delete(CHAVE_PRINTS, CHAVE_AVISO)
    return validos


def ultimo_print(prints: list[dict]) -> str | None:
    return max((p.get("em") or "" for p in prints), default="") or None


def nova(link: str | None, prints: list[dict], pc_ligado: bool, agora: datetime) -> dict | None:
    """A referência de um pedido novo. Print já mandado vale mais que o link: não precisa do PC."""
    if not link and not prints:
        return None
    quando = agora.isoformat()
    base = {"link": link, "origem": None, "arquivos": [], "midias": [], "legenda": "", "autor": "", "pedida_em": quando,
            "prints_desde": None, "ultimo_print_em": None, "pc_tentou": False, "avisar_pronta": True}
    if prints:
        return {**base, "estado": "esperando_prints", "origem": "prints", "midias": prints, "prints_desde": quando,
                "ultimo_print_em": ultimo_print(prints), "avisar_pronta": False}
    if pc_ligado:
        return {**base, "estado": "esperando_pc"}
    return {**base, "estado": "esperando_prints", "prints_desde": quando}


_CITA = re.compile(r"\b(prints?|refer[eê]ncias?|igual(zinho)?|desses?|dessas?|daqueles?|daquelas?|mesm[oa] (post|imagem|foto|ideia))\b", re.I)


def herdada(pedido: str, trabalhos: list[Trabalho], agora: datetime) -> dict | None:
    """Pedido sem link e sem print novo que fala "do print", "igual", "desse": vale a referência pronta do pedido
    anterior, se ele é de até um dia atrás (20/12/2026: o print tinha ido para o pedido de antes e este ficou sem nada)."""
    if not _CITA.search(pedido or ""):
        return None
    com = [t for t in trabalhos if (t.referencia or {}).get("estado") == "pronta" and (t.referencia or {}).get("arquivos")
           and passou(t.criado_em, agora) <= VALIDADE_REUSO_S]
    if not com:
        return None
    ref = dict(max(com, key=lambda t: t.criado_em).referencia)
    return {**ref, "midias": [], "pedida_em": agora.isoformat(), "avisar_pronta": False, "herdada": True}
