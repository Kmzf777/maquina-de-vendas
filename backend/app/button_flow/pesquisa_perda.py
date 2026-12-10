"""Pesquisa de perda: botão → `lost_reason_code` / `lost_competitor`.

Nasceu na frente F4 (06/11/2026) com os 7 motivos como botões do template. Refeita no S17
(07/12/2026) no formato decidido (N48, D5): template `joao_pesquisa_perda` com 3 botões
(Ainda quero comprar · Não vou comprar · Parar mensagens) e os motivos em LISTA na 2ª
mensagem, agora com "Não tive resposta". Textos em
`Canastra-Content-Creator/relatorios/crm-investigacao-2026-11-30/S17-textos-perda-nps-para-aprovar.txt`.

AINDA NÃO ESTÁ LIGADO: nenhum envio, runner ou gancho de inbound chama `decidir`. Quem grava
a resposta é `app/pesquisas/gravacao.py`; ligar é outra decisão do Rafael.

"Ainda estou vendo" e os motivos de condição (frete, mínimo, bônus) oferecem um novo contato
em 15 dias: a data vai para `pesquisa_respostas.chamar_em` e o contato sai sozinho pelo template
`joao_recontato` (resposta 5 C do Rafael, H62). Quem agenda o envio é a cadência do João.

Mesmo desenho da Recuperação (`flows.py` + `engine.py`): dados puros e uma decisão pura
(`decidir`), testável sem banco; o único I/O daqui é `aplicar` (motivo no card).

Rótulos: template aceita 25 caracteres por botão; a mensagem interativa (já dentro da janela
de 24 h) aceita 20 no botão e 24 na linha de lista.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from app.button_flow.engine import normalizar
from app.leads import motivo_perda as mp

logger = logging.getLogger(__name__)

FLOW_ID = "pesquisa_perda_v1"

# ── Nós ─────────────────────────────────────────────────────────────────────
NO_INICIO = "aguardando_inicio"
NO_MOTIVO = "aguardando_motivo"
NO_CONCORRENTE = "aguardando_concorrente"
NO_CONCORRENTE_TEXTO = "aguardando_concorrente_texto"
NO_PRECO = "aguardando_preco"
NO_AVISAR = "aguardando_avisar"
NO_RECONTATO = "aguardando_recontato"
NO_SEM_RESPOSTA = "aguardando_sem_resposta"
NO_ENCERRADO = "encerrado"


@dataclass(frozen=True)
class Opcao:
    """Um botão. `id` é o contrato estável (vai no payload `pesquisa_perda_v1|<id>`)."""
    id: str
    titulo: str
    codigo: str | None = None        # lost_reason_code que o clique grava (None = não muda)
    concorrente: str | None = None   # lost_competitor que o clique grava
    observacao: str | None = None    # complemento para deals.lost_reason


# ── Mensagem 1 (template, fora da janela) ───────────────────────────────────
TEMPLATE_NOME = "joao_pesquisa_perda"
TEMPLATE_CORPO = (
    "Olá, {{1}}! Aqui é o João, do Café Canastra.\n\n"
    "Há algumas semanas a gente conversou sobre café para o seu negócio e a conversa não "
    "seguiu. Tudo bem, de verdade.\n\n"
    "Posso te pedir uma ajuda rápida? Saber o que aconteceu me ajuda a melhorar. "
    "É só tocar numa opção:"
)

BOTOES_INICIO: tuple[Opcao, ...] = (
    Opcao("quero_comprar", "Ainda quero comprar"),
    Opcao("nao_vou_comprar", "Não vou comprar"),
    Opcao("parar", "Parar mensagens"),
)

MSG_QUERO_COMPRAR = "Que bom, {nome}! Já estou com a nossa conversa aqui e te chamo em seguida."
# Fora do horário: a hora vem do perfil do João (`sla_seller_config`), nunca escrita aqui
# (regra da S4, `test_nenhum_horario_fixo_no_fluxo_de_botoes`). Sem horário legível, só o dia.
MSG_QUERO_COMPRAR_FORA = "Que bom, {nome}! Te chamo {quando}."
QUANDO_SEM_HORARIO = "no próximo dia útil"
_PREFIXO_POLITICA = "ele te chama "


def quando_do_joao(frase_da_politica: str | None) -> str:
    """A frase de `valeria_politica.quando_o_vendedor_chama` ("ele te chama amanhã a partir
    das ...") sem o sujeito, para o João falar em primeira pessoa. Outro formato: ""."""
    frase = (frase_da_politica or "").strip()
    if not frase.startswith(_PREFIXO_POLITICA):
        return ""
    return frase[len(_PREFIXO_POLITICA):].strip()

# ── Mensagem 2: lista de motivos ────────────────────────────────────────────
PERGUNTA_MOTIVO = "Obrigado por responder! O que pesou mais?"
LISTA_BOTAO = "Ver opções"
BOTOES_MOTIVO: tuple[Opcao, ...] = (
    Opcao("preco", "Preço não fechou", "preco_margem"),
    Opcao("frete", "Frete", "frete"),
    Opcao("pedido_minimo", "Pedido mínimo alto", "pedido_minimo"),
    Opcao("condicao", "Faltou condição/bônus", "condicao_bonificacao"),
    Opcao("comprou_outro", "Comprei de outro", "comprou_outro"),
    Opcao("ainda_vendo", "Ainda estou vendo", "ainda_pesquisando"),
    Opcao("uso_proprio", "Era para uso próprio", "consumidor_final"),
    Opcao("sem_resposta", "Não tive resposta", "sem_resposta"),
)

# ── Mensagem 3, conforme o motivo ────────────────────────────────────────────
PERGUNTA_CONCORRENTE = "Obrigado por contar! De qual marca você comprou?"
# Textos aprovados em 09/12 ("3 A e perguntar qual marca"): a lista NÃO tem nome de marca;
# depois de escolher o tipo, o lead escreve a marca. "Outra marca (vou escrever)" do pedido
# tem 26 letras e a linha de lista do WhatsApp aceita 24: ficou "Outra marca".
BOTOES_CONCORRENTE: tuple[Opcao, ...] = (
    Opcao("conc_torrefacao", "Torrefação da região", "comprou_outro",
          observacao="comprou de torrefação da região"),
    Opcao("conc_distribuidor", "Distribuidor/atacadista", "comprou_outro",
          observacao="comprou de distribuidor/atacadista"),
    Opcao("conc_outra", "Outra marca", "comprou_outro"),
    Opcao("conc_nao_dizer", "Prefiro não dizer", "comprou_outro", observacao="preferiu não dizer a marca"),
)
_PERGUNTA_A_MARCA = frozenset({"conc_torrefacao", "conc_distribuidor", "conc_outra"})
PERGUNTA_CONCORRENTE_TEXTO = "Qual é a marca? Pode escrever o nome, por favor."

PERGUNTA_PRECO = "Entendi. Você comparou com o quê?"
BOTOES_PRECO: tuple[Opcao, ...] = (
    Opcao("preco_fornecedor", "Outro fornecedor", "preco_margem", observacao="comparou com outro fornecedor"),
    Opcao("preco_ml_site", "Preço no ML/site", "preco_margem",
          observacao="comparou com o nosso preço no Mercado Livre/site"),
    Opcao("preco_margem", "Não dava a margem", "preco_margem", observacao="não dava a margem dele"),
)

PERGUNTA_AVISAR = "Obrigado! Isso ajuda muito. Quer que eu te chame de novo daqui a 15 dias?"
BOTOES_AVISAR: tuple[Opcao, ...] = (
    Opcao("avisar_sim", "Pode chamar", observacao="pediu novo contato em 15 dias (condição)"),
    Opcao("avisar_nao", "Não precisa"),
)

PERGUNTA_RECONTATO = "Sem pressa! Quer que eu te chame de novo daqui a 15 dias?"
BOTOES_RECONTATO: tuple[Opcao, ...] = (
    Opcao("recontato_sim", "Pode chamar", observacao="pediu que o João chame em 15 dias"),
    Opcao("recontato_nao", "Não precisa"),
)
RECONTATO_DIAS = 15
TEMPLATE_RECONTATO = "joao_recontato"

PERGUNTA_SEM_RESPOSTA = (
    "Poxa, {nome}, desculpa por isso. A falha foi nossa. Quer que eu te chame para a gente retomar?"
)
BOTOES_SEM_RESPOSTA: tuple[Opcao, ...] = (
    Opcao("chamar_sim", "Pode chamar", observacao="não teve resposta nossa e pediu que o João chame"),
    Opcao("chamar_nao", "Não precisa"),
)

MSG_USO_PROPRIO = "Ah, que bom saber! Nosso café para casa está na loja: cafecanastra.com"
MSG_FECHAMENTO = "Muito obrigado pela sinceridade, {nome}. Qualquer coisa, é só chamar."

# Nó → (opções aceitas). O REGISTRO é o que um runner usaria; hoje ninguém o lê.
REGISTRO: dict[str, tuple[Opcao, ...]] = {
    NO_INICIO: BOTOES_INICIO,
    NO_MOTIVO: BOTOES_MOTIVO,
    NO_CONCORRENTE: BOTOES_CONCORRENTE,
    NO_PRECO: BOTOES_PRECO,
    NO_AVISAR: BOTOES_AVISAR,
    NO_RECONTATO: BOTOES_RECONTATO,
    NO_SEM_RESPOSTA: BOTOES_SEM_RESPOSTA,
}

# Depois do 1º clique, qual pergunta vem.
_SEGUINTE: dict[str, tuple[str, str]] = {
    "comprou_outro": (NO_CONCORRENTE, PERGUNTA_CONCORRENTE),
    "preco": (NO_PRECO, PERGUNTA_PRECO),
    "frete": (NO_AVISAR, PERGUNTA_AVISAR),
    "pedido_minimo": (NO_AVISAR, PERGUNTA_AVISAR),
    "condicao": (NO_AVISAR, PERGUNTA_AVISAR),
    "ainda_vendo": (NO_RECONTATO, PERGUNTA_RECONTATO),
    "sem_resposta": (NO_SEM_RESPOSTA, PERGUNTA_SEM_RESPOSTA),
}

_PAYLOAD_SEP = "|"


@dataclass(frozen=True)
class Decisao:
    """O que fazer com um evento. `codigo`/`concorrente` None = não mexer nesse campo."""
    proximo_no: str
    mensagens: tuple[str, ...] = ()
    botoes: tuple[Opcao, ...] = ()
    codigo: str | None = None
    concorrente: str | None = None
    observacao: str | None = None
    recontato_dias: int | None = None
    marcar_consumidor_final: bool = False
    # Volta ao João, no topo da fila ("Ainda quero comprar" ou "Pode chamar" depois de
    # "Não tive resposta").
    quer_voltar: bool = False
    # "Parar mensagens": a saída em si é do caminho de opt-out que já existe (E18,
    # `campaigns/worker.py`); aqui só se marca, para a gravação fechar a pesquisa.
    saiu: bool = False
    # A 2ª pergunta vai como LISTA (mais de 3 opções).
    lista: bool = False
    # True = evento não casou com nada do nó: o runner entrega ao humano (João).
    ao_humano: bool = False


def _id_do_payload(payload: str | None) -> str | None:
    if not payload or _PAYLOAD_SEP not in payload:
        return None
    partes = payload.split(_PAYLOAD_SEP)
    if len(partes) < 2 or partes[0] != FLOW_ID:
        return None
    return partes[1] or None


def casar(no: str, payload: str | None, titulo: str | None = None) -> Opcao | None:
    """A opção do nó que o clique representa: por payload custom, id cru ou rótulo
    (sem acento/caixa, porque quick reply de template devolve o TEXTO do botão)."""
    opcoes = REGISTRO.get(no, ())
    por_id = {o.id: o for o in opcoes}
    for chave in (_id_do_payload(payload), payload):
        if chave and chave in por_id:
            return por_id[chave]
    por_titulo = {normalizar(o.titulo): o for o in opcoes}
    return por_titulo.get(normalizar(payload)) or por_titulo.get(normalizar(titulo))


def variaveis_recontato(nome: str | None, chamar_em) -> tuple[str, str]:
    """{{1}} e {{2}} do `joao_recontato`: primeiro nome e a data combinada ("22/12")."""
    primeiro = ((nome or "").split() or [""])[0]
    return primeiro, f"{chamar_em:%d/%m}"


def _com_nome(modelo: str, nome: str) -> str:
    nome = (nome or "").strip()
    if not nome:
        return modelo.replace(", {nome}", "")
    return modelo.format(nome=nome)


def _fechamento(nome: str) -> str:
    return _com_nome(MSG_FECHAMENTO, nome)


def decidir(no: str, *, payload: str | None = None, titulo: str | None = None,
            texto: str | None = None, nome: str = "", no_horario: bool = True,
            quando: str = "") -> Decisao:
    """Função pura: estado + evento → Decisao. Nunca levanta.

    `no_horario`: o clique em "Ainda quero comprar" chegou dentro do horário do João?
    `quando`: fora do horário, quando ele chama ("amanhã a partir das ..."), de
    `quando_do_joao(valeria_politica.quando_o_vendedor_chama())`. Quem chama decide os dois.
    """
    if no == NO_CONCORRENTE_TEXTO:
        marca = mp.normalizar_concorrente(texto)
        if not marca:
            return Decisao(proximo_no=no, ao_humano=True)
        return Decisao(proximo_no=NO_ENCERRADO, mensagens=(_fechamento(nome),),
                       codigo=mp.COMPROU_OUTRO, concorrente=marca)

    opcao = casar(no, payload, titulo)
    if opcao is None:
        return Decisao(proximo_no=no, ao_humano=True)

    if no == NO_INICIO:
        if opcao.id == "quero_comprar":
            if no_horario:
                modelo = MSG_QUERO_COMPRAR
            else:
                modelo = MSG_QUERO_COMPRAR_FORA.replace(
                    "{quando}", (quando or "").strip() or QUANDO_SEM_HORARIO)
            return Decisao(proximo_no=NO_ENCERRADO, mensagens=(_com_nome(modelo, nome),),
                           quer_voltar=True)
        if opcao.id == "parar":
            return Decisao(proximo_no=NO_ENCERRADO, saiu=True)
        return Decisao(proximo_no=NO_MOTIVO, mensagens=(PERGUNTA_MOTIVO,), botoes=BOTOES_MOTIVO,
                       lista=True)

    if no == NO_MOTIVO:
        if opcao.id == "uso_proprio":
            return Decisao(proximo_no=NO_ENCERRADO, mensagens=(MSG_USO_PROPRIO, _fechamento(nome)),
                           codigo=opcao.codigo, marcar_consumidor_final=True)
        seguinte, pergunta = _SEGUINTE[opcao.id]
        opcoes = REGISTRO[seguinte]
        return Decisao(proximo_no=seguinte, mensagens=(_com_nome(pergunta, nome),), botoes=opcoes,
                       codigo=opcao.codigo, lista=len(opcoes) > 3)

    if opcao.id in _PERGUNTA_A_MARCA:
        return Decisao(proximo_no=NO_CONCORRENTE_TEXTO, mensagens=(PERGUNTA_CONCORRENTE_TEXTO,),
                       codigo=opcao.codigo, observacao=opcao.observacao)

    return Decisao(
        proximo_no=NO_ENCERRADO,
        mensagens=(_fechamento(nome),),
        codigo=opcao.codigo,
        concorrente=opcao.concorrente,
        observacao=opcao.observacao,
        recontato_dias=RECONTATO_DIAS if opcao.id in ("recontato_sim", "avisar_sim") else None,
        quer_voltar=opcao.id == "chamar_sim",
    )


def aplicar(lead_id: str, decisao: Decisao, *, deal_id: str | None = None, sb=None) -> str | None:
    """Grava a resposta no card. Devolve o deal_id gravado (None = nada gravado). Fail-soft.

    Card = `deal_id` (o da linha em `pesquisa_respostas`, vindo de `pesquisa_perda_publico`) ou o
    mais recente do lead. NÃO move o card de etapa: quem decide se o lead está perdido é o
    João. Grava só o motivo estruturado e a observação, e deixa nota no lead.
    """
    if decisao.codigo is None and decisao.observacao is None:
        return None
    try:
        if sb is None:
            from app.db.supabase import get_supabase
            sb = get_supabase()
        if not deal_id:
            rows = (sb.table("deals").select("id").eq("lead_id", lead_id)
                    .order("updated_at", desc=True).limit(1).execute().data) or []
            deal_id = rows[0]["id"] if rows else None
        if not deal_id:
            logger.warning("pesquisa_perda.aplicar: lead %s sem card", lead_id)
            return None
        update: dict[str, Any] = {}
        if decisao.codigo is not None:
            update["lost_reason_code"] = mp.codigo_ou_padrao(decisao.codigo)
            # Concorrente só acompanha comprou_outro; um clique que só confirma o código
            # (ex.: "Outra (vou escrever)") não apaga o nome já gravado.
            if update["lost_reason_code"] != mp.COMPROU_OUTRO:
                update["lost_competitor"] = None
            elif decisao.concorrente:
                update["lost_competitor"] = mp.normalizar_concorrente(decisao.concorrente)
        if decisao.observacao:
            update["lost_reason"] = f"pesquisa de perda: {decisao.observacao}"
        sb.table("deals").update(update).eq("id", deal_id).execute()
        partes = [mp.ROTULOS.get(update.get("lost_reason_code", ""), "")]
        if update.get("lost_competitor"):
            partes.append(f"comprou de {update['lost_competitor']}")
        if decisao.observacao:
            partes.append(decisao.observacao)
        sb.table("lead_notes").insert({
            "lead_id": lead_id,
            "content": "[pesquisa de perda] " + " — ".join(p for p in partes if p),
        }).execute()
        return deal_id
    except Exception as exc:
        logger.error("pesquisa_perda.aplicar: lead %s deal %s: %s", lead_id, deal_id, exc)
        return None
