"""Catálogo dos templates da cadência do João — a FONTE ÚNICA do texto (05/12/2026).

Cada template que o código envia está aqui, com corpo, categoria pedida à Meta, botões,
cabeçalho e variáveis. Os documentos para o Rafael e o arquivo de textos para criar na Meta
(`TEMPLATES-JOAO.md` / `.txt`) são GERADOS deste módulo (`python -m app.follow_up.templates_joao_doc`),
e a suíte cruza o catálogo com `cadence_joao`: template nomeado na cadência e ausente aqui,
ou presente aqui e não enviado por ninguém, quebra o teste. É o que impede o texto de
prometer o que o código não faz — o defeito que a validação de 04/12 achou em 36 de 38
mensagens do rascunho.

NADA aqui foi criado na Meta. Criar template é ato do Rafael, um grupo por vez (P11: antes
ele confere o Business Support Home). A trava de ativação da API continua valendo: cadência
com template não APROVADO não liga.

Regras que o texto segue (e que `tests/test_s3b_abertura_e_templates_2026_12_05.py` cobra):

- D5 (04/12): 1º toque só texto, sem botão; 2º com foto (R2) e botões; último só texto com
  "Parar mensagens". A saída do 1º toque é o texto digitado (`campaigns/worker.py`).
- N40: "Olá", frases curtas, primeira pessoa.
- J2: nenhum horário no texto. J3: orçamento sem validade. N33: só o João oferece kit.
- E19: a abertura tem pergunta NEUTRA (maior chance de a Meta manter como utilidade).
- E20: variável só onde o dado existe e é confiável. `{{1}}` é sempre o primeiro nome.
  O nº do orçamento e a data do último pedido vêm do banco; sem o dado o toque NÃO sai
  (`service.variaveis_do_toque`). O "negócio do lead" (cafeteria, empório…) não existe como
  campo confiável — só `leads.segmento` — e por isso não é variável: o texto diz "o seu
  negócio".
- Nenhuma resposta automática depois do clique: qualquer resposta encerra a régua e quem
  responde é o João (`service.processar_resposta_joao`).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

UTILITY = "UTILITY"
MARKETING = "MARKETING"
CABECALHO_IMAGEM = "IMAGEM"

# As variáveis que o código sabe preencher. O valor é a descrição que vai ao documento.
VAR_PRIMEIRO_NOME = "primeiro nome do lead"
VAR_NUMERO_ORCAMENTO = "número do orçamento mais recente do lead (quotes.bling_proposal_number)"
VAR_DATA_ULTIMO_PEDIDO = "data do último pedido, dia/mês (sales.sold_at da venda que disparou a régua)"

EXEMPLOS: Mapping[str, str] = {
    VAR_PRIMEIRO_NOME: "Marina",
    VAR_NUMERO_ORCAMENTO: "1284",
    VAR_DATA_ULTIMO_PEDIDO: "20/10",
}

BOTAO_RESPOSTA = "RESPOSTA RÁPIDA"
BOTAO_LINK = "LINK"


@dataclass(frozen=True)
class Botao:
    texto: str
    tipo: str = BOTAO_RESPOSTA
    url: str | None = None


@dataclass(frozen=True)
class TemplateJoao:
    nome: str
    categoria: str
    corpo: str
    quando: str                      # em que momento o código envia
    variaveis: tuple[str, ...] = (VAR_PRIMEIRO_NOME,)
    botoes: tuple[Botao, ...] = ()
    cabecalho: str | None = None
    # Caminho na base de imagens do Canastra-Content-Creator; None = a foto FALTA e
    # precisa ser produzida (R2: Claude in Chrome + ChatGPT, padrão do catálogo, com ok).
    imagem: str | None = None
    imagem_descricao: str = ""
    o_que_o_codigo_faz: str = ""


def _b(*textos: str) -> tuple[Botao, ...]:
    return tuple(Botao(t) for t in textos)


_SAI = "Qualquer resposta encerra a régua e o João assume."
# Fotos geradas pela sessão de fotos em 06/12/2026 (ChatGPT, padrão do catálogo, 1200 x 628)
# e escolhidas pelo Rafael ("1 A 2 A 3 B").
_NOVAS = "relatorios/crm-investigacao-2026-11-30/previa-templates-joao/fotos-novas"

_LISTA: tuple[TemplateJoao, ...] = (
    # ── Abertura (N37, E19): utilidade, pergunta neutra, UMA variável ───────────────
    TemplateJoao(
        "joao_abertura_atacado", UTILITY,
        "Olá, {{1}}! Aqui é o João, do Café Canastra. Recebi o seu contato sobre café no "
        "atacado e agora sigo eu com você por aqui.\n\nMe conta o que você procura?",
        quando="De 1 a 5 minutos depois do repasse (das 8h às 21h, faixa editável); lead de atacado.",
        o_que_o_codigo_faz="Sai pelo número do João se o lead ainda não escreveu a ele. Atrás "
                           "da chave abertura_automatica e do piloto por dia.",
    ),
    TemplateJoao(
        "joao_abertura_pl", UTILITY,
        "Olá, {{1}}! Aqui é o João, do Café Canastra. Recebi o seu contato sobre café com a "
        "sua marca e agora sigo eu com você por aqui.\n\nMe conta o que você procura?",
        quando="Igual à de atacado; lead de private label.",
        o_que_o_codigo_faz="Idem.",
    ),
    TemplateJoao(
        "joao_abertura_geral", UTILITY,
        "Olá, {{1}}! Aqui é o João, do Café Canastra. Recebi o seu contato e agora sigo eu "
        "com você por aqui.\n\nMe conta o que você procura?",
        quando="Igual; lead sem segmento, ou de outro segmento.",
        o_que_o_codigo_faz="Idem.",
    ),
    # ── Novo ────────────────────────────────────────────────────────────────────────
    TemplateJoao(
        "joao_novo_atacado_1", MARKETING,
        "Olá, {{1}}! É o João, do Café Canastra. Você pediu informações de café para o seu "
        "negócio e eu não quis deixar sem retorno.\n\nO primeiro pedido no atacado é a partir "
        "de R$ 500 e você pode misturar Suave, Clássico e Canela. Quer que eu te mande a tabela?",
        quando="Atacado, etapa Novo: 2 dias na etapa e 2 dias sem conversa.",
        o_que_o_codigo_faz=_SAI + ' Sem botão: a saída é "parar" ou "não quero" digitados.',
    ),
    TemplateJoao(
        "joao_novo_pl_1", MARKETING,
        "Olá, {{1}}! É o João, do Café Canastra. Você pediu informações sobre ter café com a "
        "sua marca e eu não quis deixar sem retorno.\n\nFunciona assim: você entra com a marca "
        "e a gente faz o resto, da arte da embalagem ao café torrado e embalado. O lote mínimo "
        "é de 100 pacotes por item.\n\nQuer que eu te explique o passo a passo?",
        quando="Private label, etapa Novo: 2 dias na etapa e 2 dias sem conversa.",
        o_que_o_codigo_faz=_SAI + ' Sem botão: a saída é o texto digitado.',
    ),
    TemplateJoao(
        "joao_novo_atacado_2", MARKETING,
        "Olá, {{1}}! João, do Café Canastra. Uma coisa que ajuda na hora de vender ou de "
        "servir: o nosso café tem origem para contar. Vem da nossa fazenda em Pratinha, Minas "
        "Gerais, e a gente mesmo torra em Uberlândia. Café especial, de 84 pontos.\n\nPosso "
        "montar uma sugestão de primeiro pedido para o seu negócio, para você ver como fica?",
        quando="Atacado, etapa Novo: 2 dias depois do 1º toque.",
        botoes=_b("Quero a sugestão", "Tenho uma dúvida", "Não tenho interesse"),
        cabecalho=CABECALHO_IMAGEM, imagem=f"{_NOVAS}/novo_atacado_2-recorte.jpg",
        imagem_descricao="Colhedor peneirando o café na lavoura; recorte deitado, sem a faixa de texto da original.",
        o_que_o_codigo_faz=_SAI + ' "Não tenho interesse" fecha o card como Perdido.',
    ),
    TemplateJoao(
        "joao_novo_pl_2", MARKETING,
        "Olá, {{1}}! João, do Café Canastra. Duas dúvidas comuns de quem quer a própria marca "
        "de café:\n\nO prazo é de cerca de 15 dias úteis depois da arte aprovada. E, se você já "
        "tem o seu grão, a gente também torra e embala para você.\n\nQuer ver quanto fica um "
        "primeiro lote de 100 pacotes?",
        quando="Private label, etapa Novo: 2 dias depois do 1º toque.",
        botoes=_b("Quero ver os valores", "Tenho uma dúvida", "Não tenho interesse"),
        cabecalho=CABECALHO_IMAGEM, imagem=f"{_NOVAS}/novo_pl_2-a.jpg",
        imagem_descricao="Pacote preto liso ao lado de um com \"Sua marca\" (escolha do Rafael, 06/12).",
        o_que_o_codigo_faz=_SAI + ' "Não tenho interesse" fecha o card como Perdido.',
    ),
    # ── Em conversa ─────────────────────────────────────────────────────────────────
    TemplateJoao(
        "joao_conversa_1", MARKETING,
        "Olá, {{1}}! É o João, do Café Canastra. A nossa conversa sobre o café para o seu "
        "negócio ficou parada. Foi a correria, ou ficou alguma dúvida que eu possa resolver?",
        quando="Atacado e private label, etapa Em conversa: 2 dias na etapa e 2 dias sem conversa.",
        o_que_o_codigo_faz=_SAI + ' Sem botão: a saída é o texto digitado.',
    ),
    TemplateJoao(
        "joao_conversa_atacado_2", MARKETING,
        "Olá, {{1}}! João, do Café Canastra. Para facilitar a sua decisão: posso te mandar uma "
        "sugestão de primeiro pedido, já com o frete para a sua cidade. Você vê o valor fechado "
        "e decide com calma.\n\nQuer que eu monte?",
        quando="Atacado, etapa Em conversa: 3 dias depois do 1º toque.",
        botoes=_b("Quero a sugestão", "Ainda estou vendo", "Não tenho interesse"),
        cabecalho=CABECALHO_IMAGEM,
        imagem=f"{_NOVAS}/conversa_atacado_2-recorte.jpg",
        imagem_descricao="Os três cafés juntos (Suave, Clássico e Canela 250 g) em fundo branco; recorte deitado.",
        o_que_o_codigo_faz=_SAI + " Quem monta a sugestão e calcula o frete é o João.",
    ),
    TemplateJoao(
        "joao_conversa_pl_2", MARKETING,
        "Olá, {{1}}! João, do Café Canastra. Para facilitar: no café com a sua marca, o que "
        "mais pesa no prazo é a arte da embalagem. Se a gente começa por ela, o resto anda em "
        "cerca de 15 dias úteis.\n\nQuer que eu te mande o que eu preciso para começar a arte?",
        quando="Private label, etapa Em conversa: 3 dias depois do 1º toque.",
        botoes=_b("Quero começar", "Ainda estou vendo", "Não tenho interesse"),
        cabecalho=CABECALHO_IMAGEM, imagem=f"{_NOVAS}/conversa_pl_2-a.jpg",
        imagem_descricao="Mesa de criação da embalagem, vista de cima (escolha do Rafael, 06/12).",
        o_que_o_codigo_faz=_SAI,
    ),
    # ── Proposta ────────────────────────────────────────────────────────────────────
    TemplateJoao(
        "joao_proposta_1", MARKETING,
        "Olá, {{1}}! É o João, do Café Canastra. Passando para saber se você conseguiu ver o "
        "orçamento nº {{2}} que eu te enviei.\n\nSe quiser mudar quantidade, cafés ou forma de "
        "pagamento, é só me dizer que eu refaço.",
        quando="Etapa Proposta Enviada: 1 dia na etapa, com orçamento registrado e mensagem "
               "no número do João depois dele.",
        variaveis=(VAR_PRIMEIRO_NOME, VAR_NUMERO_ORCAMENTO),
        o_que_o_codigo_faz=_SAI + " Sem orçamento registrado, ou sem mensagem depois dele, "
                           "o card não entra na régua.",
    ),
    TemplateJoao(
        "joao_proposta_2", MARKETING,
        "Olá, {{1}}! João, do Café Canastra. O seu orçamento nº {{2}} segue disponível, pelos "
        "valores da tabela atual.\n\nO que está pesando mais na decisão?",
        quando="Etapa Proposta Enviada: 3 dias depois do 1º toque.",
        variaveis=(VAR_PRIMEIRO_NOME, VAR_NUMERO_ORCAMENTO),
        botoes=_b("O valor", "O prazo ou o frete", "Não tenho interesse"),
        cabecalho=CABECALHO_IMAGEM, imagem=f"{_NOVAS}/proposta_2-recorte.jpg",
        imagem_descricao="Pacote de 500 g com a xícara da marca e grãos; recorte deitado.",
        o_que_o_codigo_faz=_SAI + " O motivo que o lead tocar aparece na conversa; o card não "
                           "é marcado sozinho.",
    ),
    # ── Despedida (3º toque, atrás da chave terceiro_toque) ───────────────────────────
    TemplateJoao(
        "joao_despedida", MARKETING,
        "Olá, {{1}}! João, do Café Canastra. Não quero te incomodar, então esta é a minha "
        "última mensagem por enquanto.\n\nSe o café voltar a ser assunto por aí, é só me "
        "responder aqui que eu retomo de onde paramos.",
        quando="3º toque de Novo (dia 4), Em conversa e Proposta (dia 7). SÓ com a chave "
               "terceiro_toque ligada (P4).",
        botoes=_b("Parar mensagens"),
        o_que_o_codigo_faz="Um dia depois, sem resposta, o card vai a Em atenção.",
    ),
    # ── Reposição do atacado (A4) ─────────────────────────────────────────────────────
    TemplateJoao(
        "joao_reposicao_45", MARKETING,
        "Olá, {{1}}! É o João, do Café Canastra. O seu último pedido com a gente foi em {{2}}. "
        "Como está o estoque de café por aí?\n\nSe quiser, eu repito o mesmo pedido ou ajusto "
        "as quantidades com você. É só me responder.",
        quando="Atacado com 1 ou 2 pedidos: no ciclo do cliente + 10 dias depois do último pedido "
               "(sem ciclo próprio: dia 52). H56/H64.",
        variaveis=(VAR_PRIMEIRO_NOME, VAR_DATA_ULTIMO_PEDIDO),
        o_que_o_codigo_faz=_SAI + ' O card vai a "Já chamado". Sem botão: a saída é o texto digitado.',
    ),
    TemplateJoao(
        "joao_reposicao_75", MARKETING,
        "Olá, {{1}}! João, do Café Canastra. A tabela de atacado atual está no botão abaixo, "
        "para você montar o próximo pedido com calma. Para quem já é cliente não tem pedido "
        "mínimo.\n\nQuando quiser, é só me dizer as quantidades.",
        quando="30 dias depois do 1º toque.",
        botoes=(Botao("Preciso repor"), Botao("Ainda tenho estoque"), Botao("Parar mensagens"),
                Botao("Ver a tabela", BOTAO_LINK, "https://tabela.cafecanastra.com")),
        cabecalho=CABECALHO_IMAGEM, imagem=f"{_NOVAS}/reposicao_75-b.jpg",
        imagem_descricao="Estante de empório com os cafés (escolha do Rafael, 06/12; no lugar da capa do Suave 500 g).",
        o_que_o_codigo_faz='"Ainda tenho estoque" adia 30 dias (editável). ' + _SAI,
    ),
    TemplateJoao(
        "joao_reposicao_105", MARKETING,
        "Olá, {{1}}! João, do Café Canastra. Esta é a minha última mensagem sobre reposição "
        "por enquanto, para não te incomodar.\n\nQuando precisar de café, é só me responder "
        "aqui que eu monto o pedido com você.",
        quando="60 dias depois do 1º toque. Nenhum toque depois de 3 ciclos ou 180 dias do último "
               "pedido.",
        botoes=_b("Parar mensagens"),
        o_que_o_codigo_faz="Um dia depois, sem resposta, o card vai a Em atenção da Reposição.",
    ),
    # ── Pós-kit (N43, K1, E21) ────────────────────────────────────────────────────────
    TemplateJoao(
        "joao_kit_chegou", UTILITY,
        "Olá, {{1}}. Aqui é o João, do Café Canastra. O seu pedido do Kit Degustação já chegou "
        "por aí? Conseguiu provar os cafés?",
        quando='Funil João - Degustação, etapa "Kit enviado": dia 14 da venda do kit, só se '
               "ninguém escreveu desde a venda.",
        o_que_o_codigo_faz=_SAI + " Sem botão.",
    ),
    TemplateJoao(
        "joao_kit_serviu", MARKETING,
        "Olá, {{1}}. É o João, do Café Canastra. Uma pergunta rápida sobre o Kit Degustação "
        "que você recebeu: o café serviu para o seu negócio?",
        quando="Dia 18 da venda do kit.",
        botoes=_b("Serviu", "Mais ou menos", "Não serviu"),
        cabecalho=CABECALHO_IMAGEM, imagem=f"{_NOVAS}/kit_serviu-a.jpg",
        imagem_descricao="As três amostras do Kit Degustação (Clássico, Canela, Suave) em pé, de "
                         "frente; gerada com as fotos reais do Rafael como referência (H53).",
        o_que_o_codigo_faz=_SAI + " Pedido como marketing: a Meta trocaria (pergunta de venda).",
    ),
    TemplateJoao(
        "joao_kit_primeiro_pedido", MARKETING,
        "Olá, {{1}}. Aqui é o João, do Café Canastra. Posso montar uma sugestão de primeiro "
        "pedido para o seu negócio, com base no que você provou no kit?\n\nSe não for o "
        "momento, é só me avisar e eu não te chamo mais sobre isso.",
        quando="Dia 26 da venda do kit.",
        botoes=_b("Parar mensagens"),
        o_que_o_codigo_faz='Um dia depois, sem resposta, o card vai a "Em atenção" da Degustação (E21).',
    ),
)

CATALOGO: Mapping[str, TemplateJoao] = {t.nome: t for t in _LISTA}

# ── Abertura por segmento ───────────────────────────────────────────────────────────
ABERTURA_POR_SEGMENTO: Mapping[str, str] = {
    "atacado": "joao_abertura_atacado",
    "private_label": "joao_abertura_pl",
    "": "joao_abertura_geral",
}


def template_da_abertura(segmento: str | None) -> str:
    """O template de abertura do segmento do lead; sem segmento conhecido, o geral. PURA."""
    return ABERTURA_POR_SEGMENTO.get((segmento or "").strip().lower(), ABERTURA_POR_SEGMENTO[""])


def variaveis_do_template(nome: str | None) -> tuple[str, ...] | None:
    """As variáveis do corpo, em ordem — ou None se o template não é do catálogo."""
    t = CATALOGO.get(nome or "")
    return t.variaveis if t else None
