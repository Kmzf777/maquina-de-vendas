"""As mensagens do robô do blog no WhatsApp (corpo + botões). Puro.

Limites da Meta para mensagem interativa: até 3 botões, título até 20 caracteres, corpo até 1024.
Id do botão: `blog:<op>:<guia>`; o roteador (`roteador.py`) desvia esses cliques antes da ValerIA.
"""
from __future__ import annotations

from app.blog.regras import contar_verificar
from app.blog.temas import tema_por_id
from app.blog.tipos import Guia

PREFIXO = "blog:"
OPS = ("fazer", "nao", "esboco", "publicar", "agendar", "descartar", "denovo")
LIMITE_CORPO = 1024
_REDE = {"youtube": "YouTube", "instagram": "Instagram", "tiktok": "TikTok"}


def botao_id(op: str, guia_id: str) -> str:
    return f"{PREFIXO}{op}:{guia_id}"


def ler_botao(payload: str | None) -> tuple[str, str] | None:
    if not payload or not payload.startswith(PREFIXO):
        return None
    partes = payload[len(PREFIXO):].split(":", 1)
    if len(partes) != 2 or partes[0] not in OPS or not partes[1]:
        return None
    return partes[0], partes[1]


def _corta(s: str, n: int = LIMITE_CORPO) -> str:
    return s if len(s) <= n else s[: n - 1] + "…"


def _nome(g: Guia) -> str:
    t = tema_por_id(g.tema)
    return f'*{t.nome}* (busca: "{t.palavra_chave}")' if t else f"*{g.tema}*"


def nome_do_post(g: Guia) -> str:
    """Toda mensagem diz de qual post fala (1º teste real, 06/12/2026: com dois posts andando, ficou confuso)."""
    if g.tipo == "em_alta":
        return f"o post em alta “{g.assunto}”"
    if g.tipo == "receita":
        return f"a receita “{g.assunto}”"
    if g.tipo == "video":
        return f"o post do vídeo “{g.assunto}”"
    if g.tipo == "atualizacao" and g.assunto:
        return f"a atualização do post “{g.assunto}”"
    t = tema_por_id(g.tema)
    nome = t.nome if t else g.tema
    return f"a atualização do guia “{nome}”" if g.tipo == "atualizacao" else f"o guia “{nome}”"


def msg_aceito(g: Guia) -> str:
    if len(g.videos) == 1:
        passo = "vou usar o que o vídeo mostra e diz, pesquisar o assunto e te mando o esboço."
    elif g.videos:
        passo = f"vou transcrever os {len(g.videos)} vídeos, pesquisar o tema e te mando o esboço."
    else:
        passo = "vou pesquisar o assunto e te mando o esboço."
    return f"✅ Fechado: {nome_do_post(g)}. {passo[0].upper() + passo[1:]}"


def msg_proposta(g: Guia, videos: list[tuple[str, str, int | None]]) -> tuple[str, list[tuple[str, str]]]:
    if g.tipo == "em_alta":
        fontes = "\n".join(f"• {u}" for u in g.fontes[:2])
        corpo = f"🔥 Em alta no mundo do café: *{g.assunto}*\nUm post curto com a visão da Canastra.\nFontes:\n{fontes}"
        return _corta(corpo), [(botao_id("fazer", g.id), "Fazer post"), (botao_id("nao", g.id), "Agora não")]
    if g.tipo == "receita":
        origem = f"do nosso vídeo: {videos[0][0]}" if videos else "receita clássica, sem vídeo nosso"
        corpo = f"🍰 Receita para o blog: *{g.assunto}* ({origem})" + ("" if videos else "\nO blog está há 3 dias sem post novo.")
        return _corta(corpo), [(botao_id("fazer", g.id), "Fazer receita"), (botao_id("nao", g.id), "Agora não")]
    linhas = "\n".join(f"• {_REDE.get(rede, rede)} · {views if views is not None else '—'} views · {url}" for url, rede, views in videos)
    if g.tipo == "video":
        corpo = f"🎬 Post de um vídeo só: *{g.assunto}*\n{linhas}\nUm post que explica o assunto a fundo e mostra o vídeo como referência."
        return _corta(corpo), [(botao_id("fazer", g.id), "Fazer post"), (botao_id("nao", g.id), "Agora não")]
    if g.tipo == "atualizacao" and g.assunto:
        corpo = f"🔄 Atualizar o post publicado *{g.assunto}*: saiu outro vídeo sobre o mesmo assunto.\n{linhas}"
        primeiro = "Atualizar post"
    elif g.tipo == "atualizacao":
        corpo = f"🔄 Atualizar guia publicado: {_nome(g)}\nVídeos novos do tema:\n{linhas}"
        primeiro = "Atualizar guia"
    else:
        corpo = f"📝 Proposta de guia: {_nome(g)}\n{len(videos)} vídeos bons sobre o tema, ainda sem guia:\n{linhas}"
        primeiro = "Fazer guia"
    return _corta(corpo), [(botao_id("fazer", g.id), primeiro), (botao_id("nao", g.id), "Agora não")]


def msg_esboco(g: Guia) -> tuple[str, list[tuple[str, str]]]:
    b = g.briefing
    cabeca = f"🧭 Esboço para aprovar ({nome_do_post(g)}): *{b.titulo}*\nBusca: \"{b.palavra_chave}\"\n\n"
    rodape = "\n\nAprovar → escrevo o guia e salvo na loja, sem publicar. Para mudar, escreva o que quer."
    corpo = cabeca + _corta(b.esboco, LIMITE_CORPO - len(cabeca) - len(rodape)) + rodape
    return corpo, [(botao_id("esboco", g.id), "Aprovar esboço"), (botao_id("descartar", g.id), "Descartar")]


def msg_revisao(g: Guia, verificar: int | None = None, custo: str | None = None) -> tuple[str, list[tuple[str, str]]]:
    r = g.rascunho
    n = contar_verificar(r.corpo_html) if verificar is None else verificar
    atual = g.tipo == "atualizacao"
    linhas = [
        f"✅ {'Atualização pronta' if atual else {'em_alta': 'Post salvo', 'receita': 'Receita salva'}.get(g.tipo, 'Guia salvo') + ' na loja (oculto)'}: *{r.titulo}*",
        f"{'No ar' if atual else 'Prévia no admin'}: {g.artigo_url if atual else g.admin_url}",
        (f"⚠️ {n} {'trecho' if n == 1 else 'trechos'} [VERIFICAR] para conferir"
         + (" (escreva o dado certo)" if atual else " e apagar no admin") + " antes de publicar.") if n else "Nenhum trecho [VERIFICAR].",
    ]
    if any(v.startswith("youtube:") for v in g.videos):
        linhas.append(f"Ao publicar, a descrição do vídeo no YouTube ganha no fim:\nGuia completo: {g.artigo_url}")
    if custo:
        linhas.append(custo)
    linhas.append("Para ajustar, escreva o que mudar.")
    botoes = [(botao_id("publicar", g.id), "Publicar")]
    if not atual:
        botoes.append((botao_id("agendar", g.id), "Agendar"))
    botoes.append((botao_id("descartar", g.id), "Descartar"))
    return _corta("\n".join(linhas)), botoes


def msg_erro(g: Guia) -> tuple[str, list[tuple[str, str]]]:
    return _corta(f"❌ Parou: {nome_do_post(g)}. Motivo: {g.erro}"), [
        (botao_id("denovo", g.id), "Tentar de novo"), (botao_id("descartar", g.id), "Descartar")]
