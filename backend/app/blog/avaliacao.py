"""Avaliação de cada vídeo antes de ele poder virar guia (decisão do Rafael, 06/12/2026).

A Canastra vai postar de tudo no Instagram e no TikTok: vídeo de afiliado, alguém só segurando o pacote e comentando,
promoção. Isso não vale um guia de blog. O Gemini lê a legenda (e a fala, se já houver transcrição) e dá um tipo e
uma nota de 0 a 10 de "quanto ensina algo útil e duradouro para quem busca no Google". Só vídeo de tipo com valor e
nota ≥ MIN_VALOR entra na seleção. O vídeo é avaliado uma vez (os campos ficam em blog_videos), e o mesmo vídeo
postado em outra rede (grupos.py) não é avaliado de novo: herda a avaliação do irmão.

Desde 10/12/2026 (Rafael: "que o blog leia de fato o vídeo postado") o Gemini ASSISTE o vídeo: recebe o arquivo, vê a
imagem e ouve a fala. Devolve o tipo, a nota, o assunto (o que o vídeo ensina), a leitura (o que aparece) e a fala com
o tempo. Curiosidade (tipo com valor) vira post só dele (selecao.propor_posts_de_video); venda (produto, afiliado,
promoção) não vira post. A legenda sozinha fica de reserva, para quando o vídeo não pode ser baixado.
"""
from __future__ import annotations

from app.blog.grupos import grupos, representante
from app.blog.tipos import Video

TIPOS_COM_VALOR = ("educativo", "dica", "preparo", "fazenda", "processo", "receita", "bastidor")
TIPOS_SEM_VALOR = ("produto", "afiliado", "promocao", "humor", "outro")
TIPOS = TIPOS_COM_VALOR + TIPOS_SEM_VALOR
TIPOS_VENDA = ("produto", "afiliado", "promocao")
MIN_VALOR = 6
LOTE = 25

PROMPT = """Você avalia vídeos curtos do Café Canastra (café especial; fazenda em Pratinha/MG) para decidir se cada um
serve de fonte para um GUIA de blog — um texto que ensina algo útil e duradouro para quem busca no Google.

Tipos (escolha um):
- educativo: explica algo sobre café (o que é café especial, torra, variedade, processo…)
- dica: dica prática para quem toma café (moagem, proporção, armazenar, erro comum)
- preparo: mostra um método de preparo (coado, prensa, drip, moka…)
- fazenda: lavoura, colheita, clima, a rotina da fazenda com explicação
- processo: secagem, beneficiamento, torra, embalagem, mostrados com explicação
- receita: receita com café (drink, sobremesa, café gelado)
- bastidor: bastidor com informação real (quem faz, como faz)
- produto: alguém segurando ou mostrando o produto e comentando, sem ensinar nada
- afiliado: vídeo de criador/afiliado divulgando o produto
- promocao: oferta, cupom, frete, lançamento, live
- humor: trend, meme, piada
- outro: o resto

Nota de 0 a 10: quanto o vídeo ENSINA algo que serve para um guia (produto/afiliado/promoção/humor ficam de 0 a 3).

Devolva só JSON: {"<id>": {"tipo": "...", "valor": 0-10, "motivo": "uma frase curta"}, ...} para todos os ids abaixo.
"""


PROMPT_ASSISTIR = PROMPT.split("Devolva só JSON")[0] + """Assista o vídeo inteiro: olhe o que aparece (objetos, mãos, texto na tela) e ouça a fala.
Devolva só JSON:
{"tipo": "...", "valor": 0-10, "motivo": "uma frase curta",
 "assunto": "o assunto que o vídeo ensina, como alguém buscaria no Google (até 80 caracteres; ex.: Para que serve a válvula do pacote de café)",
 "leitura": "2 a 4 frases do que aparece na imagem, na ordem, sem inventar",
 "fala": [{"ini": segundos, "texto": "o que é dito"}, ...] (vazio se ninguém fala)}

Legenda do post (contexto; o que vale é o vídeo):
"""


def categoria(v: Video) -> str | None:
    """curiosidade (ensina algo), venda (produto, afiliado, promoção) ou outro; None se ainda não foi avaliado."""
    if v.tipo_conteudo is None:
        return None
    if v.tipo_conteudo in TIPOS_COM_VALOR:
        return "curiosidade"
    return "venda" if v.tipo_conteudo in TIPOS_VENDA else "outro"


def serve_para_blog(v: Video) -> bool:
    return v.tipo_conteudo in TIPOS_COM_VALOR and (v.valor_blog or 0) >= MIN_VALOR


def precisa_avaliar(videos: list[Video]) -> list[Video]:
    return [v for v in videos if v.tipo_conteudo is None]


def para_avaliar(videos: list[Video]) -> list[Video]:
    """Um vídeo por conteúdo ainda sem avaliação nenhuma (o representante: YouTube, senão o de mais views)."""
    return [representante(gr) for gr in grupos(videos) if all(v.tipo_conteudo is None for v in gr)]


def para_assistir(videos: list[Video]) -> list[Video]:
    """Um vídeo por conteúdo que ninguém do grupo assistiu ainda, inclusive o acervo avaliado só pela legenda."""
    return [representante(gr) for gr in grupos(videos) if all(v.leitura is None for v in gr)]


def herdar_avaliacao(videos: list[Video]) -> list[Video]:
    """Os vídeos sem avaliação (ou sem leitura) que têm um irmão avaliado (ou assistido) em outra rede, com o dele copiado."""
    r = []
    for gr in grupos(videos):
        lido = next((v for v in gr if v.leitura is not None), None)
        feito = lido or next((v for v in gr if v.tipo_conteudo is not None), None)
        if not feito:
            continue
        for v in gr:
            if v is feito or not (v.tipo_conteudo is None or (lido and v.leitura is None)):
                continue
            r.append(v.copiar(tipo_conteudo=feito.tipo_conteudo, valor_blog=feito.valor_blog, avaliacao=feito.avaliacao,
                              assunto=feito.assunto if lido else v.assunto, leitura=feito.leitura if lido else v.leitura))
    return r


def montar_prompt(videos: list[Video]) -> str:
    blocos = []
    for v in videos:
        fala = (v.transcricao or "")[:1200]
        blocos.append(f"### id: {v.id}\nRede: {v.rede}\nLegenda: {(v.legenda or '').strip()[:1200] or '(sem legenda)'}"
                      + (f"\nFala: {fala}" if fala else ""))
    return PROMPT + "\n\n" + "\n\n".join(blocos)


def _tipo_valor(a: dict) -> tuple[str, int]:
    tipo = str(a.get("tipo") or "outro").strip().lower()
    try:
        valor = int(round(float(a.get("valor", 0))))
    except (TypeError, ValueError):
        valor = 0
    return (tipo if tipo in TIPOS else "outro"), max(0, min(10, valor))


def aplicar_leitura(v: Video, d: dict) -> Video:
    """O que o Gemini viu e ouviu no vídeo. A fala dele vira a transcrição quando o vídeo ainda não tem uma."""
    tipo, valor = _tipo_valor(d or {})
    segs = []
    for s in (d or {}).get("fala") or []:
        if isinstance(s, dict) and str(s.get("texto") or "").strip():
            try:
                ini = float(s.get("ini") or 0)
            except (TypeError, ValueError):
                ini = 0.0
            segs.append({"ini": ini, "texto": str(s["texto"]).strip()})
    mud = dict(tipo_conteudo=tipo, valor_blog=valor, avaliacao=str(d.get("motivo") or "")[:300],
               assunto=str(d.get("assunto") or "").strip()[:160] or None, leitura=str(d.get("leitura") or "").strip()[:2000])
    if not v.transcricao and segs:
        mud.update(transcricao=" ".join(s["texto"] for s in segs), segmentos=segs)
    return v.copiar(**mud)


def aplicar_avaliacoes(videos: list[Video], resposta: dict) -> list[Video]:
    """Aplica a resposta do Gemini; devolve só os vídeos que mudaram. Tipo desconhecido vira "outro"; nota fica em 0-10."""
    por_id = {v.id: v for v in videos}
    r = []
    for id_, a in (resposta or {}).items():
        v = por_id.get(id_)
        if not v or not isinstance(a, dict):
            continue
        tipo, valor = _tipo_valor(a)
        r.append(v.copiar(tipo_conteudo=tipo, valor_blog=valor, avaliacao=str(a.get("motivo") or "")[:300]))
    return r
