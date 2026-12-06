"""O agente Gemini do blog: pesquisa (busca do Google + Chromium), briefing/esboço e o guia.

Pesquisa: um laço de function calling com duas ferramentas — `pesquisar_google` (uma chamada ao Gemini com a busca
do Google ligada, que devolve o resumo e os links das fontes) e `abrir_pagina` (o Chromium). O agente decide o que
buscar e o que abrir; no fim escreve as notas: palavra-chave, perguntas reais, o que os concorrentes cobrem e falta,
e fatos com a URL da fonte.

Redação: JSON (response_mime_type), sem ferramentas. Fatos só da ficha e das transcrições; o que vier da pesquisa
entra com a fonte e marcado [VERIFICAR]; o resto também [VERIFICAR]. Quem confere as regras é `regras.py`.
"""
from __future__ import annotations

import json
import logging
import os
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
- Fatos: só os das transcrições/legendas dos vídeos e da ficha dos produtos. Fato que veio da pesquisa na web entra com o link da fonte na seção Fontes e marcado [VERIFICAR] logo depois da frase. Qualquer outro número, nome, data ou afirmação técnica também sai com [VERIFICAR]. Não invente pontuação SCA, altitude, variedade, processo ou notas de prova.
- A fazenda fica em Pratinha/MG. Nunca escreva "Medeiros" (nem o nome da estrada). "Serra da Canastra" só como descrição da região, nunca como selo, Denominação de Origem ou Indicação Geográfica.
- Proibido: alegação de saúde (emagrecer, antioxidante, prevenir ou curar doença, "faz bem para a saúde", "saudável"); preço, desconto ou valor em reais; custo ou qualquer dado interno; dizer que o texto foi feito, organizado ou revisado por IA, robô ou automação (nunca mencione IA, ChatGPT ou Gemini).
- Português do Brasil, frases curtas, voz da marca ("nós", com a experiência da fazenda e da torra). Nada de encher linguiça para bater contagem de palavras."""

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
Tamanho: 1.200 a 2.200 palavras; o que a pergunta pede, não mais. HTML simples: h2, h3, p, ul, ol, li, table, thead, tbody, tr, th, td, strong, em, a, div class="em-resumo"."""


def _mmss(s: float) -> str:
    return f"{int(s // 60)}:{int(s % 60):02d}"


def fontes_dos_videos(videos: list[Video]) -> str:
    blocos = []
    for i, v in enumerate(videos, 1):
        fala = "\n".join(f"[{_mmss(s.get('ini', 0))}] {s.get('texto', '')}" for s in (v.segmentos or [])) or (v.transcricao or "(sem fala)")
        blocos.append(f"## Vídeo {i} · {v.rede} · {v.url}\n{v.views if v.views is not None else '?'} views · "
                      f"{v.saves if v.saves is not None else '?'} salvamentos\nLegenda:\n{(v.legenda or '').strip() or '(sem legenda)'}\nFala:\n{fala}")
    return "\n\n".join(blocos)


def _cabecalho(g: Guia) -> str:
    t = tema_por_id(g.tema)
    tipo = ("É a ATUALIZAÇÃO de um guia publicado: mantenha o que está bom e encaixe o que os vídeos novos acrescentam."
            if g.tipo == "atualizacao" else "É um guia novo que consolida estes vídeos num texto só (nunca um post por vídeo).")
    return (f"Guia do blog do Café Canastra (cafecanastra.com/blogs/blog). Tema: {t.nome if t else g.tema} "
            f"(pilar {t.pilar if t else '?'}, busca sugerida \"{t.palavra_chave if t else g.tema}\"). {tipo}")


# ── pesquisa ──

FERRAMENTAS = [
    {"name": "pesquisar_google", "description": "Busca no Google em pt-BR e devolve um resumo do que os resultados dizem, com os links das fontes.",
     "parameters": {"type": "object", "properties": {"consulta": {"type": "string"}}, "required": ["consulta"]}},
    {"name": "abrir_pagina", "description": "Abre uma página num navegador de verdade e devolve o texto dela (para ler um concorrente ou uma fonte com calma).",
     "parameters": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}},
]


class Agente:
    def __init__(self, navegador=None):
        self.navegador = navegador

    async def _google(self, consulta: str) -> str:
        cfg = types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())], temperature=0.2)
        resp = await gc.get_genai_client().aio.models.generate_content(
            model=modelo_pesquisa(), contents=f"Pesquise no Google (Brasil, pt-BR): {consulta}\nResuma o que os principais resultados dizem, quem são os sites e as perguntas que aparecem.",
            config=cfg)
        texto = resp.text or ""
        links = []
        try:
            for ch in resp.candidates[0].grounding_metadata.grounding_chunks or []:
                if ch.web:
                    links.append(f"- {ch.web.title}: {ch.web.uri}")
        except (AttributeError, IndexError, TypeError):
            pass
        return f"{texto}\n\nFontes:\n" + "\n".join(links[:10])

    async def _ferramenta(self, nome: str, args: dict) -> str:
        try:
            if nome == "pesquisar_google":
                return await self._google(str(args.get("consulta", ""))[:200])
            if nome == "abrir_pagina":
                if not self.navegador:
                    return "navegador indisponível"
                return await self.navegador.ler(str(args.get("url", "")))
            return f"ferramenta desconhecida: {nome}"
        except Exception as e:  # noqa: BLE001 — o agente lê o erro e segue
            return f"falhou: {e}"

    async def pesquisar(self, g: Guia, videos: list[Video]) -> str:
        t = tema_por_id(g.tema)
        sistema = (
            "Você é o pesquisador de SEO e GEO do blog do Café Canastra (café especial; fazenda em Pratinha/MG; torra em Uberlândia). "
            "Use as ferramentas para entender a busca do tema no Google do Brasil: quem ranqueia, que tipo de página, as perguntas "
            "que as pessoas fazem, o que os concorrentes cobrem e o que falta. Faça de 3 a 8 buscas e abra de 1 a 4 páginas. "
            "Nunca abra endereço que não seja um site público. No fim, sem chamar ferramenta, escreva as NOTAS em markdown: "
            "## Palavra-chave e intenção · ## Perguntas reais · ## O que os concorrentes fazem (com links) · ## Lacuna que a Canastra cobre "
            "· ## Fatos externos úteis (cada um com a URL da fonte). Até 900 palavras."
        )
        contents = [gc.user_content(
            f"{_cabecalho(g)}\nBusca sugerida: \"{t.palavra_chave if t else g.tema}\".\n\nO que os vídeos da marca já dizem:\n{fontes_dos_videos(videos)[:6000]}")]
        tools = gc.build_tools(FERRAMENTAS)
        for _ in range(MAX_PASSOS):
            r = await gc.generate(modelo_pesquisa(), contents=contents, system_instruction=sistema, tools=tools, temperature=0.3)
            if not r.function_calls:
                return r.text or ""
            contents.append(r.content)
            for fc in r.function_calls:
                logger.info("[BLOG] pesquisa %s: %s", fc.name, json.dumps(fc.args, ensure_ascii=False)[:200])
                contents.append(gc.function_response_content(fc.name, await self._ferramenta(fc.name, fc.args)))
        contents.append(gc.user_content("Chega de ferramentas: escreva as NOTAS agora."))
        r = await gc.generate(modelo_pesquisa(), contents=contents, system_instruction=sistema, temperature=0.3)
        return r.text or ""

    # ── redação ──

    async def _json(self, prompt: str) -> dict:
        r = await gc.generate(modelo_redacao(), contents=[gc.user_content(prompt)], json_mode=True, temperature=0.5)
        texto = (r.text or "").strip()
        try:
            return json.loads(texto)
        except json.JSONDecodeError as e:
            raise ValueError(f"o Gemini não devolveu JSON válido ({e})") from e

    async def briefing(self, g: Guia, videos: list[Video]) -> Briefing:
        prompt = "\n\n".join([
            _cabecalho(g), "Notas da pesquisa:\n" + (g.pesquisa or "(sem pesquisa)"),
            "Vídeos da marca:\n" + fontes_dos_videos(videos), "Ficha dos produtos:\n" + ficha(), MODELO_GUIA, REGRAS,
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
        b = g.briefing
        prompt = "\n\n".join([
            _cabecalho(g),
            (f"Briefing aprovado pelo Rafael:\n- Busca: {b.palavra_chave}\n- Intenção: {b.intencao}\n- Título: {b.titulo}\n"
             f"- Perguntas: {' | '.join(b.perguntas)}\n- Esboço:\n{b.esboco}") if b else "",
            "Notas da pesquisa:\n" + (g.pesquisa or "(sem pesquisa)"),
            "Vídeos da marca:\n" + fontes_dos_videos(videos), "Ficha dos produtos:\n" + ficha(),
            "Produtos da loja (handle e nome; use só estes):\n" + produtos(), MODELO_GUIA, REGRAS,
            ("Pedidos de ajuste (siga todos):\n" + "\n".join(f"- {a}" for a in ajustes)) if ajustes else "",
            'Devolva só JSON: {"titulo": "H1", "handle": "url-em-minusculas-com-hifen-sem-acento", "title_tag": "até 60 caracteres, busca no começo", '
            '"description_tag": "até 155 caracteres", "resumo_html": "<p>2 a 3 linhas</p>", "corpo_html": "o guia em HTML", '
            '"tags": ["o pilar do tema"], "produtos": ["1 a 4 handles"], "alt_imagem": "texto alternativo da capa"}',
        ])
        d = await self._json(prompt)
        return Rascunho(titulo=str(d["titulo"]), handle=str(d["handle"]), title_tag=str(d["title_tag"]), description_tag=str(d["description_tag"]),
                        resumo_html=str(d.get("resumo_html") or ""), corpo_html=str(d["corpo_html"]), tags=[str(x) for x in d.get("tags") or []],
                        produtos=[str(x) for x in d.get("produtos") or []], alt_imagem=str(d.get("alt_imagem") or ""))
