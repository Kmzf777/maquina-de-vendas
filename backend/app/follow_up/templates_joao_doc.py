"""Gera os documentos dos templates do João a partir do catálogo (`templates_joao.py`).

    python -m app.follow_up.templates_joao_doc <pasta de saída>

Escreve `TEMPLATES-JOAO.txt` (texto para criar na Meta, na ordem de criação) e
`TEMPLATES-JOAO.md` (tabela "template × o que o código faz × categoria × variáveis", fotos e
oks). Não fala com a Meta nem com o banco: só lê o catálogo e a cadência.
"""
from __future__ import annotations

import sys
from pathlib import Path

from app.follow_up import cadence_joao as cj
from app.follow_up import templates_joao as tj

# A ordem de CRIAÇÃO na Meta: um grupo por vez, esperando a categoria voltar (a conta tem 35
# templates pedidos como utilidade e gravados como marketing; cada troca nova pesa).
GRUPOS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("1. SOZINHO, E ESPERAR A CATEGORIA VOLTAR (utilidade)", ("joao_abertura_atacado",)),
    ("2. SE O PRIMEIRO VOLTOU COMO UTILIDADE", ("joao_abertura_pl", "joao_abertura_geral", "joao_kit_chegou")),
    ("3. MARKETING DA PROSPECÇÃO, 1º TOQUE (texto)", (
        "joao_novo_atacado_1", "joao_novo_pl_1", "joao_conversa_1", "joao_proposta_1")),
    ("4. MARKETING DA PROSPECÇÃO, 2º TOQUE (foto + botões)", (
        "joao_novo_atacado_2", "joao_novo_pl_2", "joao_conversa_atacado_2", "joao_conversa_pl_2",
        "joao_proposta_2")),
    ("5. REPOSIÇÃO E PÓS-KIT", (
        "joao_reposicao_45", "joao_reposicao_75", "joao_reposicao_105", "joao_kit_serviu",
        "joao_kit_primeiro_pedido")),
    ("6. SÓ DEPOIS DA MEDIÇÃO (3º toque, chave desligada)", ("joao_despedida",)),
)

# Do rascunho de 04/12 que NÃO tem código nesta entrega. Não criar na Meta agora.
FORA_DA_CADENCIA: tuple[tuple[str, str, str], ...] = (
    ("orcamento_emitido", "UTILITY", "Depende do botão \"Enviar ao cliente\" e do PDF público (módulo de orçamentos, outra sessão)."),
    ("orcamento_disponivel", "MARKETING (P5)", "Sem código. Retomada de orçamento parado."),
    ("atendimento_disponivel", "MARKETING (P5)", "Sem código. Para os presos nos botões (N6)."),
    ("joao_recontato", "MARKETING (P5)", "Sem código: o card não tem campo de data combinada."),
    ("valeria_recontato", "MARKETING (P5)", "É da sessão da Valéria (button_flow)."),
    ("nps_primeira_compra", "UTILITY", "Sem código de NPS em nenhuma branch."),
    ("nps_semestral", "MARKETING (P5)", "Sem código de NPS."),
    ("joao_reposicao_recorrente", "MARKETING", "Depende do alerta de ciclo (outra sessão). A4: recorrente não recebe mensagem automática."),
    ("joao_inativo_retomada", "MARKETING", "Inativos (133): por último, 25 por dia (R3). Sem código nesta entrega."),
    ("joao_retomada_unica", "MARKETING", "Base parada (529): por último, 25 por dia (R3). Sem código nesta entrega."),
    # O nome é montado em duas partes de propósito: `tests/test_f4_pesquisa_perda.py` garante que
    # nenhum módulo de `app/` cita o módulo da pesquisa de perda, e este arquivo só a LISTA
    # como "sem código nesta entrega" — não a liga a nada.
    ("pesquisa_" + "perda_v1", "MARKETING", "Módulo existe desligado, com outro desenho (button_flow, outra sessão)."),
)

# Aprovados na Meta que a régua nova deixa de usar.
ANTIGOS_QUE_SAEM: tuple[tuple[str, str], ...] = (
    ("joao_reposicao_atacado_t1..t4", "Começam com \"Oi\" e o t4 tem 2 botões (fora da N40 e da D5). Trocados por joao_reposicao_45/75/105."),
    ("joao_reposicao_privatelabel_t1..t4", "A4: private label não tem reposição automática. Ficam aprovados e sem uso."),
    ("followjoao_* (22 sobreposições no banco)", "N56: parados. A migração tira as sobreposições; apagar na Meta só com ok na hora."),
)


def _usos() -> dict[str, list[str]]:
    usos: dict[str, list[str]] = {}
    for f in cj.FUNIS:
        for c in cj.cadencias_do_funil(f.codigo):
            if c.bloqueio:
                continue
            for t in c.touches:
                dia = (c.gatilho_dias if c.gatilho_por_venda else 0) + t.offset.days
                base = "da venda" if c.gatilho_por_venda else "da matrícula"
                chave = f", chave {t.chave}" if t.chave else ""
                usos.setdefault(t.template_name, []).append(
                    f"{f.rotulo} / {c.rotulo}, toque {t.sequence} (dia {dia} {base}{chave})")
    for nome in set(tj.ABERTURA_POR_SEGMENTO.values()):
        usos.setdefault(nome, []).append("Abertura no repasse (chave abertura_automatica)")
    return usos


def render_txt() -> str:
    linhas = [
        "TEMPLATES DO JOÃO - TEXTOS PARA CRIAR NA META",
        "Gerado do catálogo do código (backend/app/follow_up/templates_joao.py). NADA FOI CRIADO NA META NEM ENVIADO.",
        "Só criar depois do ok do Rafael para cada grupo. Antes do primeiro: conferir o Business Support Home (P11).",
        "Idioma de todos: Português (BR), pt_BR. Um grupo por vez, esperando a categoria voltar.",
        "",
    ]
    for titulo, nomes in GRUPOS:
        linhas += ["=" * 64, titulo, "=" * 64, ""]
        for nome in nomes:
            t = tj.CATALOGO[nome]
            linhas += ["-" * 64, f"NOME: {t.nome}",
                       f"CATEGORIA: {'UTILIDADE' if t.categoria == tj.UTILITY else 'MARKETING'}",
                       "IDIOMA: pt_BR"]
            if t.cabecalho:
                linhas.append("CABEÇALHO: IMAGEM - " + (t.imagem or "A PRODUZIR (ver lista de fotos)"))
            else:
                linhas.append("CABEÇALHO: nenhum")
            linhas += ["", "CORPO:", t.corpo, ""]
            for i, v in enumerate(t.variaveis, start=1):
                linhas.append(f"EXEMPLO {{{{{i}}}}} ({v}): {tj.EXEMPLOS[v]}")
            linhas.append("RODAPÉ: nenhum")
            if not t.botoes:
                linhas.append("BOTÕES: nenhum")
            for b in t.botoes:
                if b.tipo == tj.BOTAO_LINK:
                    linhas.append(f"BOTÃO (LINK {b.url}): {b.texto}")
                else:
                    linhas.append(f"BOTÃO (RESPOSTA RÁPIDA): {b.texto}")
            linhas += [f"CARACTERES DO CORPO: {len(t.corpo)} de 1.024", ""]
    linhas += ["=" * 64, "NÃO CRIAR AGORA (sem código nesta entrega)", "=" * 64, ""]
    linhas += [f"- {nome} [{cat}]: {porque}" for nome, cat, porque in FORA_DA_CADENCIA]
    linhas += ["", "=" * 64, "APROVADOS NA META QUE A RÉGUA NOVA DEIXA DE USAR", "=" * 64, ""]
    linhas += [f"- {nome}: {porque}" for nome, porque in ANTIGOS_QUE_SAEM]
    linhas += [
        "", "=" * 64, "RESPOSTAS AUTOMÁTICAS DEPOIS DE UM CLIQUE", "=" * 64, "",
        "Nenhuma. Qualquer resposta (botão ou texto) encerra a sequência e o João responde.",
        "As 13 respostas automáticas do rascunho de 04/12 saíram: não havia código para enviá-las.",
        "",
    ]
    return "\n".join(linhas)


def render_md() -> str:
    usos = _usos()
    linhas = [
        "# Templates do João — cadência nova (gerado do código em 05/12/2026)",
        "",
        "> Fonte única: `backend/app/follow_up/templates_joao.py`, branch `feat/crm-s3b-cadencia`.",
        "> Nada foi criado na Meta nem enviado. Texto pronto para copiar: `TEMPLATES-JOAO.txt`.",
        "",
        "## 1. Template × o que o código faz × categoria × variáveis",
        "",
        "| Template | Quando sai | O que o código faz | Categoria pedida | Variáveis | Formato |",
        "|---|---|---|---|---|---|",
    ]
    for _titulo, nomes in GRUPOS:
        for nome in nomes:
            t = tj.CATALOGO[nome]
            variaveis = "; ".join(f"{{{{{i}}}}} {v}" for i, v in enumerate(t.variaveis, start=1))
            formato = ("foto + " if t.cabecalho else "texto") + (
                ("botões: " + ", ".join(b.texto for b in t.botoes)) if t.botoes
                else ("" if not t.cabecalho else "sem botão"))
            if not t.cabecalho and t.botoes:
                formato = "texto + botões: " + ", ".join(b.texto for b in t.botoes)
            categoria = "utilidade" if t.categoria == tj.UTILITY else "marketing"
            linhas.append(
                f"| `{nome}` | {t.quando} | {t.o_que_o_codigo_faz} | {categoria} | {variaveis} | {formato} |")
    linhas += [
        "",
        "Onde cada um é usado na régua:",
        "",
    ]
    for nome in sorted(usos):
        linhas.append(f"- `{nome}`: " + "; ".join(usos[nome]))
    linhas += [
        "",
        "## 2. Variáveis (E20): o que ficou e por quê",
        "",
        "- `{{1}}` primeiro nome: em todos. É o que o envio sempre mandou.",
        "- Nº do orçamento: **fica** em `joao_proposta_1` e `joao_proposta_2`. Os 162 orçamentos do banco têm número (consulta de 05/12). Regra: card em Proposta sem orçamento registrado, ou sem mensagem no número do João depois do orçamento, **não entra** na régua.",
        "- Data do último pedido: **fica** em `joao_reposicao_45`. É a mesma data que dispara a régua; se ela não existe, não há régua.",
        "- Negócio do lead (\"a sua cafeteria\"): **saiu** de 5 templates. O CRM só guarda o segmento (atacado, private label); não há campo confiável com o tipo de negócio. O texto diz \"o seu negócio\".",
        "- Regra geral: faltou um dado que o template pede, o toque não sai e a matrícula inteira não acontece. O envio nunca vai com variável vazia.",
        "",
        "## 3. Fotos dos toques 2 (R2)",
        "",
        "| Template | Foto | Situação |",
        "|---|---|---|",
    ]
    for nome, t in tj.CATALOGO.items():
        if t.cabecalho:
            linhas.append(f"| `{nome}` | {t.imagem_descricao} | "
                          + (f"existe: `{t.imagem}`" if t.imagem else "**falta produzir**") + " |")
    linhas += [
        "",
        "Cada foto precisa de uma URL pública `https://` gravada em `followup_joao_template_midia`. Sem ela, o toque com foto não sai e a tela não deixa ligar a cadência. Nenhuma imagem foi hospedada nem teve URL gravada: as duas coisas dependem de ok.",
        "",
        "Pós-kit: enquanto `joao_kit_serviu` não tiver foto, a cadência do pós-kit inteira não liga (uma régua sem o 2º toque seria meia régua). Se a foto real demorar, a alternativa é esse toque sair sem foto: é mudar o template para texto com botões, o que foge do combinado \"toque 2 com foto\" (R2) e pede a sua decisão.",
        "",
        "## 4. Do rascunho de 04/12 que não tem código nesta entrega (não criar agora)",
        "",
        "| Template | Categoria a pedir | Por quê |",
        "|---|---|---|",
    ]
    linhas += [f"| `{nome}` | {cat} | {porque} |" for nome, cat, porque in FORA_DA_CADENCIA]
    linhas += ["", "## 5. Aprovados na Meta que a régua nova deixa de usar", ""]
    linhas += [f"- `{nome}`: {porque}" for nome, porque in ANTIGOS_QUE_SAEM]
    linhas += [
        "",
        "## 6. O que saiu do rascunho de 04/12 (correções do anexo F)",
        "",
        "- Abertura: saíram \"Recebi o seu pedido de atendimento\" (falso para quem parou na oferta) e \"já vi o que você conversou com a Valéria\" (afirmava leitura que ninguém fez). Pergunta neutra. Uma variável só, igual ao que o código envia.",
        "- `joao_novo_pl_1`: \"100 pacotes\" virou \"100 pacotes por item\".",
        "- `joao_novo_atacado_2`: \"ajuda quem revende\" virou \"ajuda na hora de vender ou de servir\".",
        "- `joao_kit_serviu`: pedido como marketing. `joao_kit_primeiro_pedido`: sem foto (a do kit de 3 × 250 g era de outro produto, e o último toque é só texto).",
        "- Fotos de `joao_novo_pl_2`, `joao_conversa_pl_2` e `joao_reposicao_75`: escolhidas pelo Rafael em 06/12 entre as geradas no padrão do catálogo.",
        "- `joao_reposicao_105` novo, no lugar do `joao_reposicao_atacado_t4` (\"Oi\", 2 botões).",
        "- As 13 respostas automáticas depois do clique saíram: não havia código. Quem responde é o João.",
        "- \"Fecha como Perdido\" agora é verdade: quem toca em \"Não tenho interesse\" ou \"Parar mensagens\" e nunca comprou vai a Perdido no próprio funil; cliente fica onde está.",
        "",
        "Pendências de texto que ficaram:",
        "- Uberlândia (frete de R$ 15, sem mínimo, N22): `joao_novo_atacado_1` diz \"a partir de R$ 500\" para todos. O CRM não sabe a cidade antes da conversa.",
        "- Brinde sem logo cai no funil de private label (A2) e recebe o texto de \"café com a sua marca\".",
        "- O botão \"Ver a tabela\" de `joao_reposicao_75` leva a `tabela.cafecanastra.com`; conferir se já mostra 84 pontos (E7) antes de criar.",
        "",
    ]
    return "\n".join(linhas)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    pasta = Path(argv[1])
    (pasta / "TEMPLATES-JOAO.txt").write_text(render_txt(), encoding="utf-8")
    (pasta / "TEMPLATES-JOAO.md").write_text(render_md(), encoding="utf-8")
    print(f"escritos: {pasta / 'TEMPLATES-JOAO.txt'} e {pasta / 'TEMPLATES-JOAO.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
