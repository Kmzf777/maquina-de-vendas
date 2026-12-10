"""O agente Gemini do blog: pesquisa (busca do Google + Chromium), briefing/esboço e o guia.

Pesquisa: um laço de function calling com duas ferramentas — `pesquisar_google` (uma chamada ao Gemini com a busca
do Google ligada, que devolve o resumo e os links das fontes) e `abrir_pagina` (o Chromium). O agente decide o que
buscar e o que abrir; no fim escreve as notas: palavra-chave, perguntas reais, o que os concorrentes cobrem e falta,
e fatos com a URL da fonte.

Redação: JSON (response_mime_type), sem ferramentas. Fatos só da ficha e das transcrições; o que vier da pesquisa
entra com a fonte e marcado [VERIFICAR]; o resto também [VERIFICAR]. Quem confere as regras é `regras.py`.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import tempfile
from pathlib import Path

from google.genai import types

from app.agent import gemini_client as gc
from app.blog.temas import tema_por_id
from app.blog.tipos import Briefing, Guia, Rascunho, Video

logger = logging.getLogger(__name__)
DADOS = Path(__file__).parent / "dados"
MAX_PASSOS = 12


def modelo_redacao() -> str:
    return os.environ.get("BLOG_MODEL") or "gemini-3.8-flash"


def modelo_pesquisa() -> str:
    return os.environ.get("BLOG_MODEL_PESQUISA") or "gemini-3.8-flash"


def ficha() -> str:
    return (DADOS / "ficha.md").read_text(encoding="utf-8")


def produtos() -> str:
    return (DADOS / "produtos.tsv").read_text(encoding="utf-8")


REGRAS = """Regras duras (o código confere e devolve o texto se uma falhar):
- Fatos: sobre a Canastra (fazenda, lavoura, torra, produtos), só o que está nas transcrições/legendas dos vídeos e na ficha dos produtos; o resto sobre a Canastra sai [VERIFICAR]. Fato de fora (notícia, pesquisa, número do mercado, medida de receita) entra sem [VERIFICAR] quando tem o link da fonte no próprio texto e na seção Fontes; fato de fora sem fonte sai [VERIFICAR] logo depois da frase. Não invente pontuação SCA, altitude, variedade, processo ou notas de prova.
- A fazenda fica em Pratinha/MG. Nunca escreva "Medeiros" (nem o nome da estrada). "Serra da Canastra" só como descrição da região. Pode falar de Indicação Geográfica ou Denominação de Origem de OUTRAS regiões (com fonte), mas nunca no mesmo parágrafo que Canastra, Pratinha ou a nossa fazenda: a marca não tem selo.
- Proibido: alegação de saúde (emagrecer, antioxidante, prevenir ou curar doença, "faz bem para a saúde", "saudável"); preço, desconto ou valor em reais; custo ou qualquer dado interno; dizer que o texto foi feito, organizado ou revisado por IA, robô ou automação (nunca mencione IA, ChatGPT ou Gemini).
- Concorrente: nunca cite nem linke marca, loja, fazenda ou cafeteria de café concorrente (Orfeu, Rei do Café, Unique, Rua do Café, Moka Clube, 3 Corações, Café Pilão…), nem como fonte. Fontes válidas: imprensa, universidade, órgão do setor (Conab, Embrapa, BSCA, SCA, ABIC), site de receita que não vende café.
- Direito autoral: nunca copie frase das páginas da pesquisa. Escreva com palavras próprias; se precisar citar, cite curto, entre aspas, com o link da fonte.
- Português do Brasil, frases curtas, voz da marca ("nós", com a experiência da fazenda e da torra). Nada de encher linguiça para bater contagem de palavras."""

TOM = """Tom (vale para todo post; o Rafael quer texto com cara de gente, não de revista nem de IA):
- Escreva como quem toma café e trabalha na fazenda conversando com um amigo: "a gente", frases curtas, uma opinião de verdade.
- Varie o tamanho das frases. Pode uma frase de três palavras. Pode começar com "E" ou "Mas". Nada de tom de manual.
- Conte um detalhe concreto nosso (o que se vê na lavoura, o que acontece na torra) em vez de adjetivo genérico.
- Proibido (o código barra): "no mundo do café", "no universo do café", "vale ressaltar", "vale destacar", "é importante destacar",
  "mergulhe", "desvende", "jornada", "neste artigo", "em suma", "em conclusão", "experiência sensorial única",
  "não é apenas uma bebida", "mais do que uma bebida", "fascinante", "eleve sua experiência", "sem mais delongas".
- Em alta: conversa e opinião, como quem comenta a notícia na mesa do café. Receita: carinhosa e prática.
  Guia: didático, mas próximo; a caixa "Em resumo" fica só no guia (ajuda o Google e as IAs a citarem)."""

MODELO_GUIA = """Estrutura do guia (o tema da loja já mostra título, autor, data, vídeos e produtos relacionados; o corpo NÃO repete isso):
1. Caixa "Em resumo" no topo: <div class="em-resumo"><p><strong>Em resumo:</strong> …</p></div>, 3 a 5 linhas com a resposta e os números.
2. <h2> de contexto curto, com a experiência própria da Canastra.
3. <h2>Passo a passo</h2> com <h3> numerados (gramas, °C, tempo), quando o tema pedir. Quando um passo aparece num vídeo, diga o que o vídeo mostra e ponha o link dele. Sem iframe.
4. Pelo menos uma <table> HTML de verdade.
5. 2 a 4 <h2> em forma de pergunta (as perguntas reais do briefing).
6. Um parágrafo de produto no meio, linkando /products/<handle> (só handles da lista), no máximo 2 produtos no corpo.
7. <h2>Erros comuns</h2> (sintoma → causa → ajuste), quando couber.
8. <h2>Perguntas frequentes</h2> com 4 a 6 perguntas (<h3> + 2 a 4 linhas).
9. <h2>Fontes</h2>: os vídeos usados, "nossa ficha técnica" e os links da pesquisa que você usou.
Tamanho: 1.200 a 2.200 palavras; o que a pergunta pede, não mais. HTML simples: h2, h3, p, ul, ol, li, table, thead, tbody, tr, th, td, strong, em, a, div class="em-resumo".
Fechamento OBRIGATÓRIO: o último bloco do corpo é <p class="cta">…</p>, 1 a 2 frases que convidam o leitor a provar o café da
Canastra que combina com o assunto, com o link <a href="/products/<handle>">nome</a> (só handles da lista). Tom de convite,
sem preço, sem "compre já", sem urgência falsa. Ex.: Para o seu cold brew, use o <a href="/products/…">Canastra Clássico em grãos</a>, moído grosso."""


MODELO_EM_ALTA = """Estrutura do post "em alta" (comentário de algo que está acontecendo no mundo do café):
1. Abertura de 2 a 3 frases que fisga: o fato e por que isso interessa a quem toma café, já com a nossa opinião (sem caixa de resumo).
2. <h2>O que aconteceu</h2>: os fatos, cada um com o link da fonte no texto.
3. <h2>O que isso muda para quem toma café</h2>: a leitura da Canastra, com a experiência da fazenda e da torra.
4. <h2>Perguntas frequentes</h2> com 2 a 4 perguntas, se couber.
5. <h2>Fontes</h2>: os links usados.
Tamanho: 500 a 900 palavras. Tom de quem entende de café, sem sensacionalismo. Pode citar a cotação da saca com fonte;
nunca preço de produto. HTML simples (h2, h3, p, ul, li, strong, em, a, div class="em-resumo").
Fechamento OBRIGATÓRIO: o último bloco do corpo é <p class="cta">…</p>, 1 a 2 frases que convidam o leitor a provar o café da
Canastra que combina com o assunto, com o link <a href="/products/<handle>">nome</a> (só handles da lista). Tom de convite,
sem preço, sem "compre já", sem urgência falsa. Ex.: Para o seu cold brew, use o <a href="/products/…">Canastra Clássico em grãos</a>, moído grosso."""

MODELO_RECEITA = """Estrutura da receita:
1. Abertura curta e pessoal: quando a gente faz essa receita, para quem ela é, quanto tempo leva e quanto rende (sem caixa de resumo).
2. <h2>Ingredientes</h2> em <ul>, com medidas (gramas, ml), indicando o café da Canastra que combina (link /products/<handle>, só handles da lista).
3. <h2>Modo de preparo</h2> em <ol>, passos curtos.
4. <h2>Dicas</h2>: moagem, temperatura, variações.
5. <h2>Perguntas frequentes</h2> com 2 a 4 perguntas.
6. <h2>Fontes</h2>: o nosso vídeo, se houver, e as referências da pesquisa.
Tamanho: 400 a 900 palavras. Se a receita veio de um vídeo nosso, as medidas do vídeo valem; se não, use as da pesquisa com a fonte.
HTML simples (h2, h3, p, ul, ol, li, table, strong, em, a, div class="em-resumo").
Fechamento OBRIGATÓRIO: o último bloco do corpo é <p class="cta">…</p>, 1 a 2 frases que convidam o leitor a provar o café da
Canastra que combina com o assunto, com o link <a href="/products/<handle>">nome</a> (só handles da lista). Tom de convite,
sem preço, sem "compre já", sem urgência falsa. Ex.: Para o seu cold brew, use o <a href="/products/…">Canastra Clássico em grãos</a>, moído grosso."""


MODELO_VIDEO = """Estrutura do post de UM vídeo nosso (o vídeo aparece na página pelo tema da loja; o corpo explica o assunto e referencia o vídeo):
1. Caixa "Em resumo" no topo: <div class="em-resumo"><p><strong>Em resumo:</strong> …</p></div>, 2 a 4 linhas com a resposta direta.
2. Abertura curta que conta o que o vídeo mostra (use "O que aparece no vídeo" e a fala) e põe o link dele: <a href="URL do vídeo">no nosso vídeo</a>.
3. <h2> que explica o porquê, a fundo: vá além do vídeo com os fatos da pesquisa, cada um com o link da fonte.
4. <h2> do que isso muda na prática para quem toma café em casa, quando couber (passos, números, uma <table> se ajudar).
5. 1 a 3 <h2> em forma de pergunta (as perguntas reais do briefing).
6. <h2>Perguntas frequentes</h2> com 3 a 5 perguntas (<h3> + 2 a 4 linhas).
7. <h2>Fontes</h2>: o nosso vídeo (link) e os links da pesquisa que você usou.
Tamanho: 600 a 1.200 palavras. Um post por vídeo: não puxe outros assuntos. HTML simples: h2, h3, p, ul, ol, li, table, thead, tbody, tr, th, td, strong, em, a, div class="em-resumo".
Fechamento OBRIGATÓRIO: o último bloco do corpo é <p class="cta">…</p>, 1 a 2 frases que convidam o leitor a provar o café da
Canastra que combina com o assunto, com o link <a href="/products/<handle>">nome</a> (só handles da lista). Tom de convite,
sem preço, sem "compre já", sem urgência falsa."""


def _modelo(g: Guia) -> str:
    if g.tipo == "atualizacao" and g.assunto:  # atualização de um post de vídeo
        return MODELO_VIDEO
    return {"em_alta": MODELO_EM_ALTA, "receita": MODELO_RECEITA, "video": MODELO_VIDEO}.get(g.tipo, MODELO_GUIA)


def _mmss(s: float) -> str:
    return f"{int(s // 60)}:{int(s % 60):02d}"


def fontes_dos_videos(videos: list[Video]) -> str:
    blocos = []
    for i, v in enumerate(videos, 1):
        fala = "\n".join(f"[{_mmss(s.get('ini', 0))}] {s.get('texto', '')}" for s in (v.segmentos or [])) or (v.transcricao or "(sem fala)")
        visto = f"\nO que aparece no vídeo:\n{v.leitura}" if v.leitura else ""
        blocos.append(f"## Vídeo {i} · {v.rede} · {v.url}\n{v.views if v.views is not None else '?'} views · "
                      f"{v.saves if v.saves is not None else '?'} salvamentos\nLegenda:\n{(v.legenda or '').strip() or '(sem legenda)'}{visto}\nFala:\n{fala}")
    return "\n\n".join(blocos)


def _cabecalho(g: Guia) -> str:
    if g.tipo == "em_alta":
        return (f"Post \"em alta\" do blog do Café Canastra (cafecanastra.com/blogs/blog): comentar \"{g.assunto}\". "
                f"Fontes já achadas: {', '.join(g.fontes) or 'nenhuma'}.")
    if g.tipo == "receita":
        return (f"Receita do blog do Café Canastra (cafecanastra.com/blogs/blog, pilar receitas): \"{g.assunto}\". "
                + ("Ela vem do nosso vídeo abaixo." if g.videos else "Não há vídeo nosso: é uma receita clássica."))
    if g.tipo == "video" or (g.tipo == "atualizacao" and g.assunto):
        acao = ("É a ATUALIZAÇÃO de um post publicado: mantenha o que está bom e encaixe o que o vídeo novo acrescenta."
                if g.tipo == "atualizacao" else "O post explica a fundo o assunto do vídeo, mostra o vídeo como referência (link) e vai além dele com a pesquisa.")
        return f"Post do blog do Café Canastra (cafecanastra.com/blogs/blog) a partir de UM vídeo nosso: \"{g.assunto}\". {acao}"
    t = tema_por_id(g.tema)
    tipo = ("É a ATUALIZAÇÃO de um guia publicado: mantenha o que está bom e encaixe o que os vídeos novos acrescentam."
            if g.tipo == "atualizacao" else "É um guia novo que consolida estes vídeos num texto só (nunca um post por vídeo).")
    return (f"Guia do blog do Café Canastra (cafecanastra.com/blogs/blog). Tema: {t.nome if t else g.tema} "
            f"(pilar {t.pilar if t else '?'}, busca sugerida \"{t.palavra_chave if t else g.tema}\"). {tipo}")


REDIRECIONADOR = "vertexaisearch.cloud.google.com/grounding-api-redirect"


async def resolver_links(urls: list[str]) -> list[str]:
    """A busca do Gemini devolve as fontes como redirecionamento temporário do Google: segue até o site de verdade.
    Redirecionamento que não resolve sai da lista (link morto no blog, nunca). Link normal fica como está."""
    import httpx
    r: list[str] = []
    async with httpx.AsyncClient(timeout=15, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"}) as c:
        for u in urls:
            if REDIRECIONADOR not in u:
                r.append(u)
                continue
            try:
                resp = await c.get(u)
                final = str(resp.url)
                if resp.status_code < 400 and REDIRECIONADOR not in final:
                    r.append(final)
            except httpx.HTTPError:
                continue
    return list(dict.fromkeys(r))


# ── pesquisa ──

FERRAMENTAS = [
    {"name": "pesquisar_google", "description": "Busca no Google em pt-BR e devolve um resumo do que os resultados dizem, com os links das fontes.",
     "parameters": {"type": "object", "properties": {"consulta": {"type": "string"}}, "required": ["consulta"]}},
    {"name": "abrir_pagina", "description": "Abre uma página num navegador de verdade e devolve o texto dela (para ler um concorrente ou uma fonte com calma).",
     "parameters": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}},
]


LIMITE_INLINE = 18 * 1024 * 1024  # acima disso o vídeo sobe pela Files API do Gemini
PASTA_LIDAS = Path(tempfile.gettempdir()) / "blog-lidas"


class Agente:
    def __init__(self, navegador=None, medidor=None, baixar=None):
        self.navegador = navegador
        self.medidor = medidor  # custos.Medidor: cada chamada ao Gemini e cada busca viram custo (do guia em curso)
        self.baixar = baixar    # async (Video, pasta) -> Path do arquivo de vídeo (transcricao.baixar_video)
        self._guia: str | None = None

    # ── páginas lidas na pesquisa (para conferir que o texto não copia nenhuma; Lei 9.610/98) ──

    def _arquivo_lidas(self, guia_id: str) -> Path:
        return PASTA_LIDAS / f"{''.join(c for c in guia_id if c.isalnum() or c in '-_')}.json"

    def _guardar_lida(self, url: str, texto: str) -> None:
        if not self._guia:
            return
        try:
            PASTA_LIDAS.mkdir(parents=True, exist_ok=True)
            arq = self._arquivo_lidas(self._guia)
            lidas = json.loads(arq.read_text(encoding="utf-8")) if arq.exists() else []
            lidas.append([url, texto[:60000]])
            arq.write_text(json.dumps(lidas, ensure_ascii=False), encoding="utf-8")
        except (OSError, ValueError):
            logger.exception("[BLOG] não guardei a página lida")

    def textos_lidos(self, guia_id: str) -> list[tuple[str, str]]:
        try:
            return [(u, t) for u, t in json.loads(self._arquivo_lidas(guia_id).read_text(encoding="utf-8"))]
        except (OSError, ValueError):
            return []

    async def _medir(self, modelo: str, uso, buscas: int = 0) -> None:
        if not self.medidor:
            return
        try:
            if uso is not None:
                entrada = getattr(uso, "prompt_token_count", 0) or 0
                saida = (getattr(uso, "candidates_token_count", 0) or 0) + (getattr(uso, "thoughts_token_count", 0) or 0)
                await self.medidor.tokens(self._guia, modelo, entrada, saida)
            if buscas:
                await self.medidor.buscas(self._guia, buscas)
        except Exception:  # noqa: BLE001 — medir nunca derruba o trabalho
            logger.exception("[BLOG] falha ao registrar custo")

    async def _google(self, consulta: str) -> str:
        cfg = types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())], temperature=0.2)
        resp = await gc.get_genai_client().aio.models.generate_content(
            model=modelo_pesquisa(), contents=f"Pesquise no Google (Brasil, pt-BR): {consulta}\nResuma o que os principais resultados dizem, quem são os sites e as perguntas que aparecem.",
            config=cfg)
        await self._medir(modelo_pesquisa(), getattr(resp, "usage_metadata", None), buscas=1)
        texto = resp.text or ""
        brutos: list[tuple[str, str]] = []
        try:
            for ch in resp.candidates[0].grounding_metadata.grounding_chunks or []:
                if ch.web and ch.web.uri:
                    brutos.append((ch.web.title or "", ch.web.uri))
        except (AttributeError, IndexError, TypeError):
            pass
        links = []
        for titulo, uri in brutos[:10]:
            real = await resolver_links([uri])
            if real:
                links.append(f"- {titulo}: {real[0]}")
        return f"{texto}\n\nFontes (endereços reais; use só estes):\n" + "\n".join(links)

    async def _ferramenta(self, nome: str, args: dict) -> str:
        try:
            if nome == "pesquisar_google":
                return await self._google(str(args.get("consulta", ""))[:200])
            if nome == "abrir_pagina":
                if not self.navegador:
                    return "navegador indisponível"
                url = str(args.get("url", ""))
                texto = await self.navegador.ler(url)
                self._guardar_lida(url, texto or "")
                return texto
            return f"ferramenta desconhecida: {nome}"
        except Exception as e:  # noqa: BLE001 — o agente lê o erro e segue
            return f"falhou: {e}"

    async def pesquisar(self, g: Guia, videos: list[Video]) -> str:
        self._guia = g.id
        t = tema_por_id(g.tema)
        foco = {
            "em_alta": "Leia as fontes da notícia (abra os links com abrir_pagina), confirme os fatos em mais uma fonte e veja como outros sites trataram o assunto. ",
            "receita": "Ache as medidas e o passo a passo de referência da receita em 2 ou 3 fontes confiáveis e as dúvidas que as pessoas têm. ",
            "video": "Aprofunde o assunto do vídeo: o porquê, os números e as dúvidas que as pessoas têm, em 2 ou 3 fontes confiáveis. ",
        }.get(g.tipo, "")
        sistema = (foco + 
            "Você é o pesquisador de SEO e GEO do blog do Café Canastra (café especial; fazenda em Pratinha/MG; torra em Uberlândia). "
            "Use as ferramentas para entender a busca do tema no Google do Brasil: quem ranqueia, que tipo de página, as perguntas "
            "que as pessoas fazem, o que os concorrentes cobrem e o que falta. Faça de 3 a 8 buscas e abra de 1 a 4 páginas. "
            "Nunca abra endereço que não seja um site público. No fim, sem chamar ferramenta, escreva as NOTAS em markdown: "
            "## Palavra-chave e intenção · ## Perguntas reais · ## O que os concorrentes fazem (com links) · ## Lacuna que a Canastra cobre "
            "· ## Fatos externos úteis (cada um com a URL da fonte). Até 900 palavras."
        )
        contents = [gc.user_content(
            f"{_cabecalho(g)}\nBusca sugerida: \"{g.assunto or (t.palavra_chave if t else g.tema)}\".\n\nO que os vídeos da marca já dizem:\n{fontes_dos_videos(videos)[:6000]}")]
        tools = gc.build_tools(FERRAMENTAS)
        for _ in range(MAX_PASSOS):
            r = await gc.generate(modelo_pesquisa(), contents=contents, system_instruction=sistema, tools=tools, temperature=0.3)
            await self._medir(modelo_pesquisa(), r.usage_metadata)
            if not r.function_calls:
                return r.text or ""
            contents.append(r.content)
            for fc in r.function_calls:
                logger.info("[BLOG] pesquisa %s: %s", fc.name, json.dumps(fc.args, ensure_ascii=False)[:200])
                contents.append(gc.function_response_content(fc.name, await self._ferramenta(fc.name, fc.args)))
        contents.append(gc.user_content("Chega de ferramentas: escreva as NOTAS agora."))
        r = await gc.generate(modelo_pesquisa(), contents=contents, system_instruction=sistema, temperature=0.3)
        await self._medir(modelo_pesquisa(), r.usage_metadata)
        return r.text or ""

    # ── redação ──

    async def _json(self, prompt: str) -> dict:
        r = await gc.generate(modelo_redacao(), contents=[gc.user_content(prompt)], json_mode=True, temperature=0.5)
        await self._medir(modelo_redacao(), r.usage_metadata)
        texto = (r.text or "").strip()
        try:
            return json.loads(texto)
        except json.JSONDecodeError as e:
            raise ValueError(f"o Gemini não devolveu JSON válido ({e})") from e

    async def briefing(self, g: Guia, videos: list[Video]) -> Briefing:
        self._guia = g.id
        prompt = "\n\n".join([
            _cabecalho(g), "Notas da pesquisa:\n" + (g.pesquisa or "(sem pesquisa)"),
            "Vídeos da marca:\n" + fontes_dos_videos(videos), "Ficha dos produtos:\n" + ficha(), _modelo(g), TOM, REGRAS,
            ("Pedidos de ajuste do Rafael (siga todos):\n" + "\n".join(f"- {a}" for a in g.ajustes)) if g.ajustes else "",
            'Devolva só JSON: {"palavra_chave": "...", "intencao": "1 frase", "titulo": "H1 até 70 caracteres", '
            '"perguntas": ["4 a 6 perguntas reais"], "esboco": "esboço em markdown: ## e ### na ordem do modelo, 1 linha do que vai em cada e de qual vídeo (link) sai"}',
        ])
        d = await self._json(prompt)
        b = Briefing(palavra_chave=str(d["palavra_chave"]), intencao=str(d["intencao"]), titulo=str(d["titulo"]),
                     perguntas=[str(x) for x in d["perguntas"]], esboco=str(d["esboco"]))
        if not b.esboco.strip():
            raise ValueError("esboço vazio")
        return b

    async def rascunho(self, g: Guia, videos: list[Video], ajustes: list[str]) -> Rascunho:
        self._guia = g.id
        b = g.briefing
        prompt = "\n\n".join([
            _cabecalho(g),
            (f"Briefing aprovado pelo Rafael:\n- Busca: {b.palavra_chave}\n- Intenção: {b.intencao}\n- Título: {b.titulo}\n"
             f"- Perguntas: {' | '.join(b.perguntas)}\n- Esboço:\n{b.esboco}") if b else "",
            "Notas da pesquisa:\n" + (g.pesquisa or "(sem pesquisa)"),
            "Vídeos da marca:\n" + fontes_dos_videos(videos), "Ficha dos produtos:\n" + ficha(),
            "Produtos da loja (handle e nome; use só estes):\n" + produtos(), _modelo(g), TOM, REGRAS,
            ("Pedidos de ajuste (siga todos):\n" + "\n".join(f"- {a}" for a in ajustes)) if ajustes else "",
            'Devolva só JSON: {"titulo": "H1", "handle": "url-em-minusculas-com-hifen-sem-acento", "title_tag": "até 60 caracteres, busca no começo", '
            '"description_tag": "até 155 caracteres", "resumo_html": "<p>2 a 3 linhas</p>", "corpo_html": "o guia em HTML", '
            '"tags": ["o pilar do tema"], "produtos": ["1 a 4 handles"], "alt_imagem": "texto alternativo da capa"}',
        ])
        d = await self._json(prompt)
        return Rascunho(titulo=str(d["titulo"]), handle=str(d["handle"]), title_tag=str(d["title_tag"]), description_tag=str(d["description_tag"]),
                        resumo_html=str(d.get("resumo_html") or ""), corpo_html=str(d["corpo_html"]), tags=[str(x) for x in d.get("tags") or []],
                        produtos=[str(x) for x in d.get("produtos") or []], alt_imagem=str(d.get("alt_imagem") or ""))

    # ── avaliação dos vídeos e busca do "em alta" ──

    async def avaliar_videos(self, videos: list[Video]) -> dict:
        """{id: {tipo, valor, motivo}} para um lote de vídeos (avaliacao.py decide o que serve)."""
        from app.blog.avaliacao import montar_prompt
        self._guia = None
        return await self._json(montar_prompt(videos))

    async def assistir(self, v: Video) -> dict:
        """O Gemini assiste o vídeo (imagem e som) e devolve tipo, nota, motivo, assunto, leitura e fala (avaliacao.py)."""
        from app.blog.avaliacao import PROMPT_ASSISTIR
        if not self.baixar:
            raise RuntimeError("sem baixador de vídeo")
        self._guia = None
        pasta = Path(tempfile.mkdtemp(prefix="blog-assistir-"))
        cliente = gc.get_genai_client()
        enviado = None
        try:
            arq = await self.baixar(v, pasta)
            mime = "video/webm" if arq.suffix.lower() == ".webm" else "video/mp4"
            if arq.stat().st_size <= LIMITE_INLINE:
                parte = types.Part.from_bytes(data=arq.read_bytes(), mime_type=mime)
            else:
                enviado = await cliente.aio.files.upload(file=str(arq), config={"mime_type": mime})
                for _ in range(60):
                    if str(getattr(enviado.state, "name", enviado.state)) != "PROCESSING":
                        break
                    await asyncio.sleep(5)
                    enviado = await cliente.aio.files.get(name=enviado.name)
                parte = types.Part.from_uri(file_uri=enviado.uri, mime_type=mime)
            resp = await cliente.aio.models.generate_content(
                model=modelo_redacao(), contents=[parte, PROMPT_ASSISTIR + ((v.legenda or "").strip()[:1500] or "(sem legenda)")],
                config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.2))
            await self._medir(modelo_redacao(), getattr(resp, "usage_metadata", None))
            try:
                return json.loads((resp.text or "").strip())
            except json.JSONDecodeError as e:
                raise ValueError(f"o Gemini não devolveu JSON válido ao assistir {v.url} ({e})") from e
        finally:
            shutil.rmtree(pasta, ignore_errors=True)
            if enviado is not None:
                try:
                    await cliente.aio.files.delete(name=enviado.name)
                except Exception:  # noqa: BLE001 — o arquivo expira sozinho em 48 h
                    logger.warning("[BLOG] não apaguei o vídeo enviado ao Gemini")

    async def buscar_em_alta(self) -> list:
        """Notícias e tendências da semana no mundo do café: busca do Google, depois JSON com categoria e fontes."""
        from app.blog.em_alta import PROMPT_BUSCA, PROMPT_EXTRAIR, Candidato
        self._guia = None
        pesquisa = await self._google(PROMPT_BUSCA)
        d = await self._json(PROMPT_EXTRAIR + pesquisa)
        r = []
        for c in d.get("candidatos") or []:
            try:
                r.append(Candidato(assunto=str(c["assunto"])[:160], resumo=str(c.get("resumo") or ""),
                                   categoria=str(c.get("categoria") or "outro"), relevancia=int(c.get("relevancia") or 0), concorrente=bool(c.get("concorrente")),
                                   fontes=await resolver_links([str(u) for u in c.get("fontes") or [] if str(u).startswith("http")])))
            except (KeyError, TypeError, ValueError):
                continue
        return r
