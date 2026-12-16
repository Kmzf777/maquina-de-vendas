"""As mensagens do agente de feed no WhatsApp (corpo + botões). Puro.

Limites da Meta para mensagem interativa: até 3 botões, título até 20 caracteres, corpo até 1024.
Id do botão: `feed:<op>:<post>`; o roteador da central desvia esses cliques antes da ValerIA.
"""
from __future__ import annotations

from app.feed.tipos import Post, Trabalho

PREFIXO = "feed:"
OPS = ("publicar", "agendar", "descartar")
LIMITE_CORPO = 1000   # 1024 da Meta menos o prefixo "🖼️ Feed: " que a central põe
_LINHA = {"consumo": "quem toma café", "empresas": "cafeteria e marca própria"}


def botao_id(op: str, post_id: str) -> str:
    return f"{PREFIXO}{op}:{post_id}"


def ler_botao(payload: str | None) -> tuple[str, str] | None:
    if not payload or not payload.startswith(PREFIXO):
        return None
    partes = payload[len(PREFIXO):].split(":", 1)
    if len(partes) != 2 or partes[0] not in OPS or not partes[1]:
        return None
    return partes[0], partes[1]


def nome_do_post(p: Post) -> str:
    """Toda mensagem diz de qual post fala (lição do blog, 06/12/2026)."""
    return f"o post “{p.titulo}”"


def resumo(texto: str, limite: int = 140) -> str:
    """O pedido numa linha só, cortado: cabe numa mensagem que cita o que o Rafael pediu."""
    t = " ".join((texto or "").split())
    return t if len(t) <= limite else t[: limite - 1] + "…"


def msg_estudio_comecou(t: Trabalho, p: Post | None) -> str:
    if t.tipo == "criar" or not p:
        return f"🛠️ O estúdio começou a desenhar o post novo que você pediu: “{resumo(t.texto)}”. A prévia chega aqui quando ficar pronta."
    return f"🛠️ O estúdio começou a ajustar {nome_do_post(p)}: “{resumo(t.texto)}”. A nova prévia chega aqui quando ficar pronta."


def msg_estudio_erro(t: Trabalho, p: Post | None, motivo: str) -> str:
    if t.tipo == "criar" or not p:
        return f"❌ O estúdio não conseguiu desenhar o post novo que você pediu (“{resumo(t.texto)}”). Motivo: {resumo(motivo, 400)}"
    return (f"❌ O estúdio não conseguiu ajustar {nome_do_post(p)} (“{resumo(t.texto)}”). Motivo: {resumo(motivo, 400)} "
            "A prévia anterior continua valendo.")


def bloqueio_de_publicacao(p: Post) -> list[str]:
    """Os portões antes de publicar: por que este post NÃO pode ir ao Instagram agora (lista vazia = pode)."""
    motivos = []
    reprovadas = [str(x) for x in p.laudo.get("reprovadas") or []]
    if reprovadas:
        motivos.append(f"a conferência reprovou a lâmina {', '.join(reprovadas)}")
    try:
        verificar = int(p.laudo.get("verificar") or 0)
    except (TypeError, ValueError):
        verificar = 1
    if verificar > 0:
        motivos.append(f"o laudo aponta {verificar} {'trecho' if verificar == 1 else 'trechos'} [VERIFICAR] sem fonte")
    if not p.legenda.strip():
        motivos.append("a legenda está vazia")
    elif "[verificar]" in p.legenda.lower():
        motivos.append("a legenda ainda tem [VERIFICAR]")
    if not p.laminas or len(p.laminas_jpg) != len(p.laminas):
        motivos.append("faltam os arquivos JPEG das lâminas (reenvie o post pelo estúdio)")
    elif len(p.laminas) > 10:
        motivos.append(f"o Instagram aceita até 10 lâminas e este post tem {len(p.laminas)}")
    return motivos


def _laudo(p: Post) -> str:
    reprovadas = p.laudo.get("reprovadas") or []
    verificar = int(p.laudo.get("verificar") or 0)
    partes = []
    if reprovadas:
        partes.append(f"⚠️ Lâminas reprovadas na conferência: {', '.join(str(x) for x in reprovadas)}.")
    if verificar:
        partes.append(f"⚠️ {verificar} {'trecho' if verificar == 1 else 'trechos'} [VERIFICAR] sem fonte.")
    return " ".join(partes) or "Conferência automática: sem pendência."


# Mediana dos carrosséis da conta de outubro a dezembro de 2026 (especificação, seção 13): a régua do resultado.
MEDIANA_ALCANCE, MEDIANA_ENVIOS = 428, 3.5


def msg_resultado(p: Post) -> str:
    """O resultado de 48 h. A ordem é a meta do agente: seguidores ganhos, visitas ao perfil, envios e alcance."""
    r = p.resultado or {}

    def n(chave: str, um: str, varios: str, vazio: str) -> str:
        v = r.get(chave)
        if v is None:
            return f"{vazio}: sem dado"
        return f"{v:,} {um if v == 1 else varios}".replace(",", ".")

    alcance = r.get("reach")
    linhas = [
        f"📊 Resultado de 48 h de {nome_do_post(p)}",
        f"• {n('follows', 'seguidor ganho', 'seguidores ganhos', 'seguidores ganhos')}",
        f"• {n('profile_visits', 'visita ao perfil', 'visitas ao perfil', 'visitas ao perfil')}",
        f"• {n('shares', 'envio', 'envios', 'envios')} (mediana dos carrosséis: {str(MEDIANA_ENVIOS).replace('.', ',')})",
        (f"• alcance: {alcance:,}".replace(",", ".") if alcance is not None else "• alcance: sem dado") + f" (mediana dos carrosséis: {MEDIANA_ALCANCE})",
        f"• {n('saved', 'salvamento', 'salvamentos', 'salvamentos')}, {n('likes', 'curtida', 'curtidas', 'curtidas')}, "
        f"{n('comments', 'comentário', 'comentários', 'comentários')}",
    ]
    if p.permalink:
        linhas.append(p.permalink)
    return "\n".join(linhas)


def msg_previa(p: Post) -> tuple[str, list[tuple[str, str]]]:
    n = len(p.laminas)
    cabeca = (f"Prévia de {nome_do_post(p)} (versão {p.versao}): {n} {'lâmina' if n == 1 else 'lâminas'}"
              f"{', ' + p.tipo if p.tipo else ''}, para {_LINHA.get(p.linha, p.linha)}.\n{_laudo(p)}\n\nLegenda:\n")
    rodape = "\n\nPara ajustar, escreva ou mande áudio dizendo o que mudar."
    sobra = LIMITE_CORPO - len(cabeca) - len(rodape)
    legenda = p.legenda.strip() or "(sem legenda ainda)"
    if len(legenda) > sobra:
        legenda = legenda[: max(sobra - 1, 0)] + "…"
    botoes = [(botao_id("publicar", p.id), "Publicar"), (botao_id("agendar", p.id), "Agendar"),
              (botao_id("descartar", p.id), "Descartar")]
    return cabeca + legenda + rodape, botoes
