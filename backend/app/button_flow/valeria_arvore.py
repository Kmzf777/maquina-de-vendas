"""A árvore de dezembro/2026 da ValerIA de botões (v1), atrás de uma chave.

Mesma v1 (`flow_state.flow = valeria_botoes_v1`), mesma engine, outro desenho de telas.
Com `VALERIA_ARVORE_DEZ` desligada (padrão) nada muda: `nos()` e `terminais()` devolvem
o registry de sempre. Ligada, entram as decisões do Rafael de 30/11/2026 (DECISOES.md):

  9.  caminho de BRINDE: compra por CPF, sem pergunta de CNPJ. Desde 05/12/2026 (A2,
      R4, E23) o brinde é PRIVATE LABEL nos dados: a tela B0 pergunta "com a sua logo
      ou embalagem Canastra?"; com logo segue as telas do private label (P2 em diante);
      sem logo vai por B1 → B2 → B3, com preço da tabela de atacado e mínimo de R$ 500
      (N20). O repasse sai marcado "brinde" (`valeria_resumo.e_brinde`, `TAG_BRINDE`);
  16. atacado: preço, mínimo e frete na 2ª tela (NP, logo depois do tipo de negócio);
  17. private label: faixa de preço e lote mínimo na tela da oferta (P4/P4b), quando a
      política trouxer os números (`valeria_politica.faixa_pl`/`lote_pl`);
  18. menu com a linha de brinde (a reescrita do texto vem da F4);
  21. humano a um toque: linha "Falar com uma pessoa" no menu e botão na tela de preço.

TEXTOS PROVISÓRIOS. Todo `corpo` e rótulo novo aqui está marcado e espera a redação da
F4 e o ok do Rafael; os números vêm de `valeria_politica` (fonte: POLITICA-B2B.md, F1).
A tela "Fluxo da Valéria" continua editando `corpo` e rótulos por cima.

Por que módulo à parte e não edição do registry: o registry é o contrato verificado por
tests/test_valeria_registry_2026_09_29.py e é o que está em produção. A chave precisa
ligar e desligar a árvore inteira de uma vez, sem deploy, e conversas no meio do
atendimento precisam continuar achando o seu nó: por isso `NOS_TODOS` é a união das duas.
"""
from __future__ import annotations

import os
from dataclasses import replace

from app.button_flow import valeria_politica as politica
from app.button_flow import valeria_registry as reg

CHAVE_ENV = "VALERIA_ARVORE_DEZ"


def ligada() -> bool:
    return (os.getenv(CHAVE_ENV) or "").strip().lower() in ("1", "on", "true", "yes")


def _para(botoes: tuple[reg.Botao, ...], destino: str) -> tuple[reg.Botao, ...]:
    return tuple(replace(b, destino=destino) for b in botoes)


# ── Telas novas (PROVISÓRIO: redação da F4) ─────────────────────────────────
_NP = reg.No(
    id="NP", rotulo_interno="NP · Preço, mínimo e frete", tela="botoes", ramo="atacado",
    corpo=(
        "{precos}\n\n"
        "o primeiro pedido é a partir de {minimo}, e você pode misturar os cafés como "
        "quiser.\n\n"
        "o frete é {frete}.\n\n"
        "esse formato serve pra você?"
    ),
    produto="Clássico 250g",
    botoes=(
        reg.Botao("serve", "Serve pra mim", "N2"),
        reg.Botao("falar_joao", "Falar com o João", "T_HANDOFF"),
        reg.Botao("nao_agora", "Não agora", "T_ADIAR"),
    ),
)

# Rodada 2, N38 e N4 (30/11/2026): quem pede humano ANTES de ver preço recebe na hora
# preço, mínimo e frete e, logo abaixo, o botão "Falar com o João" (dois toques). Vale
# para quem pede sem ter escolhido ramo: linha "Falar com uma pessoa" do menu, "Tenho
# uma dúvida" do consumo e o texto "atendente" digitado no menu.
# `ramo="entrada"` de propósito: passar por aqui NÃO faz do lead um lead de atacado. O
# card dele vai para "João - Atacado" por outra regra (`effects`, N4), sem gravar
# `leads.segmento`.
_NH = reg.No(
    id="NH", rotulo_interno="NH · Pediu humano: preço antes", tela="botoes", ramo="entrada",
    corpo=(
        "claro! já te deixo com o João, nosso vendedor.\n\n"
        "{precos}\n\n"
        "o primeiro pedido é a partir de {minimo}.\n\n"
        "o frete é {frete}.\n\n"
        "é só tocar aqui embaixo 👇"
    ),
    produto="Clássico 250g",
    botoes=(
        reg.Botao("falar_joao", "Falar com o João", "T_HANDOFF"),
        reg.Botao("nao_agora", "Não agora", "T_ADIAR"),
    ),
)
# E23 (05/12/2026): a tela de preço do atacado mostra 250 g, 500 g e 1 kg. O bloco
# inteiro é o marcador `{precos}`, montado no envio (`valeria_runner._contexto_de_envio`)
# com o preço de cada produto no catálogo: linha sem preço some, e sem nenhum preço some
# o bloco, cabeçalho junto. "gira em torno de" é o qualificador obrigatório de preço.
TABELA_DE_PRECOS: dict[str, tuple[str, tuple[tuple[str, str], ...]]] = {
    "NP": ("pra você já ter a base, no atacado o Clássico gira em torno de:",
           (("250 g", "Clássico 250g"), ("500 g", "Clássico 500g"), ("1 kg", "Clássico 1kg"))),
    "NH": ("pra você já ir sabendo, no atacado o Clássico gira em torno de:",
           (("250 g", "Clássico 250g"), ("500 g", "Clássico 500g"), ("1 kg", "Clássico 1kg"))),
}

# O preço da NH é o do ATACADO, mas o nó não é do ramo: quem resolve `{preco}` precisa
# saber em que setor do catálogo procurar.
# B3 e B0b são telas do brinde: private label nos dados, preço da tabela de atacado.
SETOR_DO_PRECO = {"NH": "atacado", "B0b": "atacado", "B3": "atacado"}

# Marca do lead de brinde no CRM. `add_tags_to_lead` procura o nome EXATO e devolve em
# silêncio se a tag não existir: criar a tag "Brinde" no CRM é passo de quem liga a chave.
TAG_BRINDE = "Brinde"

# ── Brinde (A2, R4, E23): private label nos dados; regra comercial da N20 ───
_B0 = reg.No(
    id="B0", rotulo_interno="B0 · Brinde: logo ou Canastra", tela="botoes",
    ramo="private_label",
    corpo=(
        "boa ideia de presente! e pode ser no CPF, não precisa de CNPJ.\n\n"
        "o brinde vai com a sua logo na embalagem ou na embalagem da Canastra?"
    ),
    botoes=(
        reg.Botao("com_logo", "Com a minha logo", "P2"),
        reg.Botao("canastra", "Embalagem Canastra", "B1"),
        reg.Botao("nao_sei", "Ainda não sei", "B0b"),
    ),
)
_B0B = reg.No(
    id="B0b", rotulo_interno="B0b · Brinde: os dois jeitos", tela="botoes",
    ramo="private_label",
    corpo=(
        "te mostro os dois jeitos:\n\n"
        "• com a sua logo: {faixa_pl}, em lote mínimo de {lote_pl}\n"
        "• na embalagem da Canastra: o Clássico 250g gira em torno de {preco} a unidade, "
        "e o primeiro pedido é a partir de {minimo}\n\n"
        "nos dois a compra pode ser no CPF.\n\n"
        "qual combina mais?"
    ),
    produto="Clássico 250g",
    botoes=(
        reg.Botao("com_logo", "Com a minha logo", "P2"),
        reg.Botao("canastra", "Embalagem Canastra", "B1"),
        reg.Botao("falar_joao", "Falar com o João", "T_HANDOFF_PL"),
    ),
)
_B1 = reg.No(
    id="B1", rotulo_interno="B1 · Brinde: quantidade", tela="botoes", ramo="private_label",
    corpo="são quantos presentes, mais ou menos?",
    botoes=(
        reg.Botao("ate50", "Até 50", "B2"),
        reg.Botao("ate200", "50 a 200", "B2"),
        reg.Botao("mais200", "Mais de 200", "B2"),
    ),
)
_B2 = reg.No(
    id="B2", rotulo_interno="B2 · Brinde: prazo", tela="botoes", ramo="private_label",
    corpo="e pra quando você precisa dos presentes em mãos?",
    botoes=(
        reg.Botao("dias15", "Próximos 15 dias", "B3"),
        reg.Botao("mes", "Este mês ou o outro", "B3"),
        reg.Botao("sem_data", "Ainda sem data", "B3"),
    ),
)
_B3 = reg.No(
    id="B3", rotulo_interno="B3 · Brinde: oferta + encaminhamento", tela="foto_botoes",
    ramo="private_label",
    corpo=(
        "esse é o Clássico 250g — torra escura, notas amadeiradas e caramelizadas, 84 "
        "pontos, da nossa fazenda na Serra da Canastra.\n\n"
        "gira em torno de {preco} a unidade.\n\n"
        "o primeiro pedido é a partir de {minimo}.\n\n"
        "o frete é {frete}.\n\n"
        "gostaria de ser encaminhado ao vendedor?"
    ),
    foto="atacado/foto_1_classico.jpg",
    produto="Clássico 250g",
    botoes=(
        reg.Botao("sim", "Sim, quero falar", "T_HANDOFF_PL"),
        reg.Botao("nao_agora", "Não agora", "T_ADIAR"),
    ),
)

# Linha do P4/P4b que a faixa de preço substitui (decisão 17).
_LINHA_PL_ANTIGA = "o valor por pacote sai do catálogo, conforme o lote."
_LINHA_PL_NOVA = "{faixa_pl}, em lote mínimo de {lote_pl}."


def _com_faixa_pl(no: reg.No) -> reg.No:
    """P4/P4b com preço e lote mínimo (decisão 17).

    O lote vem da política (100 unidades). O preço (`{faixa_pl}`) é resolvido no envio:
    da variável `VALERIA_POLITICA_FAIXA_PL` ou, sem ela, do menor preço de 250 g do
    setor private label no catálogo. Sem preço a linha inteira some.
    """
    if not politica.lote_pl():
        return no
    return replace(no, corpo=no.corpo.replace(_LINHA_PL_ANTIGA, _LINHA_PL_NOVA))


# E23: a descrição do Clássico é a da ficha do João (30/11/2026).
_CLASSICO_ANTIGO = "notas de caramelo e chocolate"
_CLASSICO_NOVO = "notas amadeiradas e caramelizadas"


def _com_ficha_do_classico(no: reg.No) -> reg.No:
    return replace(no, corpo=no.corpo.replace(_CLASSICO_ANTIGO, _CLASSICO_NOVO))


def _nos_dez() -> dict[str, reg.No]:
    base = reg.NOS
    n0 = base["N0"]
    por_id = {b.id: b for b in n0.botoes}
    menu = (
        por_id["negocio"],
        por_id["marca"],
        reg.Botao("brinde", "Pra brinde", "B0",
                  descricao="presente de empresa, evento, fim de ano"),
        por_id["consumo"],
        por_id["exportacao"],
        reg.Botao("pessoa", "Falar com uma pessoa", "NH",
                  descricao="um vendedor te chama"),
    )
    c1 = base["C1"]
    return {
        **base,
        "N0": replace(n0, botoes=menu),
        "N1": replace(base["N1"], botoes=_para(base["N1"].botoes, "NP")),
        "NP": _NP,
        "NH": _NH,
        "N5": _com_ficha_do_classico(base["N5"]),
        # "Tenho uma dúvida" do consumo também passa pela tela de preço (N38).
        "C1": replace(c1, botoes=tuple(
            replace(b, destino="NH") if b.id == "duvida" else b for b in c1.botoes)),
        "B0": _B0, "B0b": _B0B, "B1": _B1, "B2": _B2, "B3": _B3,
        "P4": _com_faixa_pl(base["P4"]),
        "P4b": _com_faixa_pl(base["P4b"]),
    }


def nos() -> dict[str, reg.No]:
    """Os nós que valem AGORA (antes dos overrides de tela)."""
    return _nos_dez() if ligada() else reg.NOS


CHAVE_TEXTO_HORARIO = "VALERIA_REPASSE_TEXTO_HORARIO"

# Decisão 15: o texto do repasse diz quando o João chama, pelo horário (marcador
# `{quando}`, resolvido por `valeria_politica.quando_o_vendedor_chama`). PROVISÓRIO.
_CORPO_HANDOFF = "perfeito, já chamei o João Brás aqui\n\n{quando}"
_CORPO_HANDOFF_PL = ("show, já chamei o João Brás aqui\n\n{quando}\n\n"
                     "ele te detalha tudo e dá o próximo passo contigo")


def texto_por_horario() -> bool:
    return (os.getenv(CHAVE_TEXTO_HORARIO) or "").strip().lower() in ("1", "on", "true", "yes")


def terminais() -> dict[str, reg.Terminal]:
    if not texto_por_horario():
        return reg.TERMINAIS
    return {
        **reg.TERMINAIS,
        "T_HANDOFF": replace(reg.TERMINAIS["T_HANDOFF"], corpo=_CORPO_HANDOFF),
        "T_HANDOFF_PL": replace(reg.TERMINAIS["T_HANDOFF_PL"], corpo=_CORPO_HANDOFF_PL),
    }


# União das duas árvores: quem lê "que nó é este?" fora do turno (varreduras, ramo do
# estado) precisa achar o nó mesmo depois de a chave mudar no meio de um atendimento.
NOS_TODOS: dict[str, reg.No] = {**reg.NOS, "NP": _NP, "NH": _NH, "B0": _B0, "B0b": _B0B,
                                "B1": _B1, "B2": _B2, "B3": _B3}

# Telas em que o lead já viu preço (para "sumiu antes/depois do preço").
NOS_COM_PRECO = reg.NOS_COM_PRECO | {"NP", "NH", "B3"}
# Telas do brinde sem logo (a oferta delas é a B3). Brinde COM logo anda pelas telas do
# private label, e a oferta dele é a P4.
_NOS_DO_BRINDE_SEM_LOGO = frozenset({"B0", "B0b", "B1", "B2"})


def tela_de_preco(no_atual: str, estado: dict | None) -> str | None:
    """Para onde vai quem DIGITA pedindo gente (N38), ou None para o repasse direto.

    Quem já viu preço (está numa tela de preço ou passou por uma) vai direto ao
    vendedor. Quem não viu passa antes pela tela de preço do caminho em que está:
    atacado → NP, brinde sem logo → B3, private label e brinde com logo → P4 (a oferta
    já tem "Sim, quero falar"),
    sem ramo ou consumo → NH. Exportação vai direto ao Arthur: não há preço a mostrar.
    """
    est = estado if isinstance(estado, dict) else {}
    respondidos = {r.get("no") for r in est.get("respostas") or [] if isinstance(r, dict)}
    if no_atual in NOS_COM_PRECO or respondidos & NOS_COM_PRECO:
        return None
    no = NOS_TODOS.get(no_atual)
    ramo = est.get("ramo") or (no.ramo if no is not None else None)
    if ramo == "exportacao":
        return None
    if no_atual in _NOS_DO_BRINDE_SEM_LOGO:
        return "B3"
    if ramo == "atacado":
        return "NP"
    if ramo == "private_label":
        return "P4"
    return "NH"

# Telas de OFERTA: preço ou proposta + "gostaria de ser encaminhado?". Quem para aqui
# de 2 a 22 h vai ao vendedor com card (decisão 14). A NP fica de fora de propósito: é a
# 2ª tela do atacado, e mandar ao João todo mundo que só disse o tipo de negócio
# encheria o quadro de gente que ainda não respondeu nada.
NOS_DE_OFERTA = frozenset({"N5", "N5b", "P4", "P4b", "B3"})

# Botões que são pedido explícito de gente (decisão 22: marcado "pediu humano").
BOTOES_PEDE_HUMANO = frozenset({"pessoa", "duvida"})
