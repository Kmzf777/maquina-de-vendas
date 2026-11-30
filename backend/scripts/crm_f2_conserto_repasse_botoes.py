"""Conserto retroativo dos repasses do fluxo de botões da ValerIA (F2, 30/11/2026).

O repasse dos botões não criava card, não gravava `leads.segmento` nem responsável
(431 leads repassados desde 01/10/2026, 390 sem card). O código já foi corrigido em
`app/button_flow/effects.py`; este script cuida de quem ficou para trás, conforme as
decisões do Rafael (Canastra-Content-Creator/relatorios/crm-investigacao-2026-11-30/
DECISOES.md, itens 4 e 11):

  segmento  grava `leads.segmento` e `leads.assigned_to` em TODOS os repassados pelos
            botões desde 01/10/2026 que estejam sem um dos dois. Não cria card.
  cards     para os repasses dos últimos 30 dias (padrão; `--dias`): leva o card ao
            funil do vendedor (move o que existir em funil de entrada, senão cria).
  presos    os leads parados em T_HUMANO, T_ADIADO ou T_SEM_CNPJ com a última mensagem
            sem resposta: IA desligada, humano no controle, card no funil do João,
            nota e evento de repasse com motivo "resgate". NÃO grava `metadata.handoff`
            (para não gerar conversão de anúncio de um lead antigo) e NÃO agenda o
            contato automático do João, a não ser com `--com-contato-automatico`.

NENHUM subcomando envia mensagem ao lead. Todos rodam em SIMULAÇÃO por padrão: listam o
que fariam e não escrevem nada. Só `--aplicar` grava.

Uso (dentro do container da API, depois do deploy):
    python -m scripts.crm_f2_conserto_repasse_botoes segmento
    python -m scripts.crm_f2_conserto_repasse_botoes cards --dias 30
    python -m scripts.crm_f2_conserto_repasse_botoes presos
    python -m scripts.crm_f2_conserto_repasse_botoes segmento --aplicar
"""
from __future__ import annotations

import argparse
import logging
import os
from collections import Counter
from datetime import datetime, timedelta, timezone

logger = logging.getLogger("crm_f2_conserto")

DESDE = "2026-10-01T03:00:00+00:00"      # 01/10/2026 00:00 em Brasília
PAGINA = 500
NOS_PRESOS = ("T_HUMANO", "T_ADIADO", "T_SEM_CNPJ")

_RAMO_DO_TERMINAL = {"T_HANDOFF_PL": "private_label", "T_HANDOFF_ARTHUR": "exportacao"}
# Cliques que dizem o ramo quando o estado é anterior a 12/11 (não tinha `ramo`).
_CLIQUES_DO_RAMO = {
    "atacado": {"negocio", "cafeteria", "loja", "ate30", "ate100", "mais100", "cnpj", "mei",
                "trocar", "segundo", "comecar", "dias15", "quantidade"},
    "private_label": {"marca", "tenho_marca", "criar_zero", "tenho_graos", "ate500",
                      "mais500", "dias30", "meses23"},
    "exportacao": {"exportacao", "europa", "eua", "asia", "america_latina",
                   "oriente_medio", "cnpj_proprio", "voces_exportam", "revender",
                   "representante"},
    "consumo": {"consumo", "duvida"},
}


def _sb():
    from app.db.supabase import get_supabase
    return get_supabase()


def _paginar(consulta_de) -> list[dict]:
    linhas: list[dict] = []
    inicio = 0
    while True:
        pagina = consulta_de().range(inicio, inicio + PAGINA - 1).execute().data or []
        linhas.extend(pagina)
        if len(pagina) < PAGINA:
            return linhas
        inicio += PAGINA


def repasses_dos_botoes(sb) -> dict[str, dict]:
    """Último repasse dos botões de cada lead desde 01/10: {lead_id: {conversation_id, at}}."""
    marcadores = _paginar(lambda: (
        sb.table("messages").select("lead_id, conversation_id, created_at")
        .eq("role", "system").gte("created_at", DESDE)
        .like("content", "[encaminhar_humano] Lead encaminhado%")
        .ilike("content", "%bot de bot%")
        .order("created_at").order("id")))
    ultimo: dict[str, dict] = {}
    for m in marcadores:
        if m.get("lead_id"):
            ultimo[m["lead_id"]] = {"conversation_id": m.get("conversation_id"),
                                    "at": m.get("created_at")}
    return ultimo


def ramo_da_conversa(sb, conversa: dict | None) -> str | None:
    """Ramo pelo estado; se o estado é antigo, pelos botões que o lead tocou."""
    estado = (conversa or {}).get("flow_state") or {}
    if isinstance(estado, dict):
        if estado.get("ramo"):
            return estado["ramo"]
        if estado.get("node") in _RAMO_DO_TERMINAL:
            return _RAMO_DO_TERMINAL[estado["node"]]
    if not (conversa or {}).get("id"):
        return None
    cliques = (sb.table("messages").select("metadata, created_at")
               .eq("conversation_id", conversa["id"]).eq("role", "user")
               .order("created_at", desc=True).limit(60).execute().data) or []
    for linha in cliques:                       # do mais novo para o mais velho
        payload = (linha.get("metadata") or {}).get("payload")
        for ramo, ids in _CLIQUES_DO_RAMO.items():
            if payload in ids:
                return ramo
    return None


def _lead(sb, lead_id: str) -> dict | None:
    linhas = (sb.table("leads").select("*").eq("id", lead_id).limit(1).execute().data) or []
    return linhas[0] if linhas else None


def _conversa(sb, conversation_id: str | None) -> dict | None:
    if not conversation_id:
        return None
    linhas = (sb.table("conversations").select("*").eq("id", conversation_id)
              .limit(1).execute().data) or []
    return linhas[0] if linhas else None


def _funil_do_card(sb, lead_id: str) -> str | None:
    """Nome do funil do card aberto do lead, ou None se não há card aberto."""
    from app.leads.service import get_open_deal
    deal = get_open_deal(lead_id)
    if not deal or not deal.get("pipeline_id"):
        return None
    p = (sb.table("pipelines").select("name").eq("id", deal["pipeline_id"])
         .limit(1).execute().data) or []
    return p[0]["name"] if p else "?"


def _curto(lead_id: str) -> str:
    return str(lead_id)[:8]


# ── segmento ────────────────────────────────────────────────────────────────
def cmd_segmento(sb, aplicar: bool) -> Counter:
    from app.button_flow.effects import segmento_do_repasse
    from app.leads.service import update_lead, vendor_user_id_for_segment
    from app.leads.repasse import vendedor_do_repasse

    conta: Counter = Counter()
    for lead_id, rep in repasses_dos_botoes(sb).items():
        lead = _lead(sb, lead_id)
        if not lead:
            conta["lead não encontrado"] += 1
            continue
        ramo = ramo_da_conversa(sb, _conversa(sb, rep["conversation_id"]))
        segmento = segmento_do_repasse(lead, ramo)
        reserva = segmento != "exportacao"
        responsavel = vendor_user_id_for_segment(segmento) or vendedor_do_repasse(
            segmento=None, vendedor="Joao Bras" if reserva else "Arthur",
            reserva_joao=reserva)[0]
        campos: dict = {}
        if segmento and not lead.get("segmento"):
            campos["segmento"] = segmento
        if responsavel and not lead.get("assigned_to"):
            campos["assigned_to"] = responsavel
        if not campos:
            conta["já completo" if segmento else "ramo desconhecido (não mexe)"] += 1
            continue
        conta[f"grava {'+'.join(sorted(campos))} ({segmento or 'sem segmento'})"] += 1
        if aplicar:
            update_lead(lead_id, **campos)
    return conta


# ── cards ───────────────────────────────────────────────────────────────────
def cmd_cards(sb, aplicar: bool, dias: int) -> Counter:
    from app.button_flow import effects
    from app.leads.repasse import vendedor_do_repasse
    from app.leads.service import SEGMENT_HANDOFF_PIPELINE

    corte = datetime.now(timezone.utc) - timedelta(days=dias)
    os.environ["VALERIA_REPASSE_CRIA_CARD"] = "on"
    conta: Counter = Counter()
    for lead_id, rep in repasses_dos_botoes(sb).items():
        if datetime.fromisoformat(str(rep["at"]).replace("Z", "+00:00")) < corte:
            conta[f"repasse com mais de {dias} dias (sem card, por decisão)"] += 1
            continue
        lead = _lead(sb, lead_id)
        if not lead or lead.get("opt_out"):
            conta["opt-out ou não encontrado (não mexe)"] += 1
            continue
        ramo = ramo_da_conversa(sb, _conversa(sb, rep["conversation_id"]))
        segmento = effects.segmento_do_repasse(lead, ramo)
        # Sem ramo com funil de vendedor (dúvida do consumo, pedido no menu): o card vai
        # para "João - Atacado" (Rodada 2, N4), igual ao repasse novo.
        destino = (SEGMENT_HANDOFF_PIPELINE.get(segmento or "")
                   or SEGMENT_HANDOFF_PIPELINE[effects.FUNIL_DE_QUEM_PEDE_HUMANO])
        funil = _funil_do_card(sb, lead_id)
        if funil and funil == destino:
            conta[f"já está em {destino}"] += 1
            continue
        if funil and not funil.startswith("Valeria - "):
            conta[f"card em '{funil}' (não mexe)"] += 1
            continue
        acao = (f"move de '{funil}' para '{destino}'" if funil and destino
                else f"cria card em '{destino or 'funil da categoria ' + str(segmento)}'")
        conta[acao] += 1
        if aplicar:
            reserva = segmento != "exportacao"
            vid, nome = vendedor_do_repasse(
                segmento=None, vendedor="Joao Bras" if reserva else "Arthur",
                reserva_joao=reserva)
            ok = effects._levar_ao_quadro_do_vendedor(
                lead, segmento=segmento, vendedor_id=vid, vendedor=nome,
                motivo="bot de botões da ValerIA: card retroativo do repasse de "
                       f"{str(rep['at'])[:10]}")
            if not ok:
                conta["FALHA ao criar/mover (ver log)"] += 1
    return conta


# ── presos ──────────────────────────────────────────────────────────────────
def presos(sb) -> list[dict]:
    """Conversas da v1 em terminal sem repasse cuja última mensagem é do lead."""
    convs = _paginar(lambda: (
        sb.table("conversations").select("*")
        .eq("flow_state->>flow", "valeria_botoes_v1")
        .in_("flow_state->>node", list(NOS_PRESOS)).order("id")))
    saida = []
    for conv in convs:
        ultimas = (sb.table("messages").select("role, content, created_at")
                   .eq("conversation_id", conv["id"]).in_("role", ["user", "assistant"])
                   .order("created_at", desc=True).limit(1).execute().data) or []
        if ultimas and ultimas[0]["role"] == "user":
            saida.append({"conversa": conv, "ultima": ultimas[0]})
    return saida


def cmd_presos(sb, aplicar: bool, com_contato: bool) -> Counter:
    from app.agent.handoff import handoff_system_marker
    from app.button_flow import effects
    from app.button_flow import valeria_resumo as resumo_lead
    from app.button_flow import valeria_runner as v1
    from app.conversations.service import update_conversation
    from app.leads import qualificado, repasse
    from app.leads.service import save_message, update_lead

    os.environ["VALERIA_REPASSE_CRIA_CARD"] = "on"
    conta: Counter = Counter()
    for item in presos(sb):
        conv, ultima = item["conversa"], item["ultima"]
        estado = conv.get("flow_state") or {}
        no = estado.get("node")
        lead = _lead(sb, conv.get("lead_id"))
        if not lead or lead.get("opt_out"):
            conta["opt-out ou não encontrado (não mexe)"] += 1
            continue
        if lead.get("human_control") is True:
            conta["já com humano no controle (não mexe)"] += 1
            continue
        ramo = ramo_da_conversa(sb, conv)
        segmento = effects.segmento_do_repasse(lead, ramo)
        conta[f"{no} → João ({segmento or 'sem segmento'})"] += 1
        print(f"  {_curto(lead['id'])}  {no:<11} {str(ultima['created_at'])[:10]}  "
              f"{(ultima.get('content') or '')[:70]!r}")
        if not aplicar:
            continue
        vid, nome = repasse.vendedor_do_repasse(segmento=None, vendedor="Joao Bras")
        motivo = (f"{effects.FLUXO_VALERIA}: resgate — preso em {no} sem resposta desde "
                  f"{str(ultima['created_at'])[:10]}")
        update_lead(lead["id"], ai_enabled=False, human_control=True)
        effects._levar_ao_quadro_do_vendedor(
            lead, segmento=segmento, vendedor_id=vid, vendedor=nome, motivo=motivo)
        marcador = save_message(lead["id"], "system", handoff_system_marker(nome, motivo),
                                conversation_id=conv["id"])
        mid, mat = repasse.marcador_id_e_data(marcador)
        # Lead antigo: repassado, mas não "qualificado" (decisão 22).
        original = qualificado.registrar_qualificado
        qualificado.registrar_qualificado = lambda **_kw: False
        try:
            with repasse.motivo_do_repasse(
                    repasse.MOTIVO_PEDIU_VENDEDOR,
                    {"qualificado": False, "pediu_humano": True}):
                repasse.registrar_repasse(
                    lead_id=lead["id"], conversation_id=conv["id"], message_id=mid,
                    occurred_at=mat, source="button_flow", vendedor_id=vid, vendedor=nome,
                    segmento=segmento, motivo=motivo)
        finally:
            qualificado.registrar_qualificado = original
        digitados = v1._textos_digitados(conv["id"])
        resumo = resumo_lead.resumo(resumo_lead.respostas_do(estado), digitados, ramo,
                                    repasse.MOTIVO_PEDIU_VENDEDOR)
        effects.anotar(lead["id"], conv["id"],
                       f"➡️ [RESGATE p/ {nome}] {motivo}. {resumo}".strip())
        update_conversation(conv["id"], flow_state={
            **estado, "node": effects_destino(ramo), "resgate": str(ultima["created_at"])})
        if com_contato:
            effects._agendar_contato_do_vendedor(
                lead, conv["id"], vendedor_id=vid, vendedor=nome,
                fluxo=effects.FLUXO_VALERIA)
    return conta


def effects_destino(ramo: str | None) -> str:
    from app.button_flow import valeria_registry as reg
    return reg.HANDOFF_DO_RAMO.get(ramo or "", reg.HANDOFF_PADRAO)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.WARNING)
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("comando", choices=("segmento", "cards", "presos"))
    ap.add_argument("--aplicar", action="store_true",
                    help="grava de verdade (sem isto, só simula)")
    ap.add_argument("--dias", type=int, default=30,
                    help="cards: idade máxima do repasse, em dias")
    ap.add_argument("--com-contato-automatico", action="store_true",
                    help="presos: agenda também o template do João (envia mensagem)")
    args = ap.parse_args(argv)

    sb = _sb()
    modo = "APLICANDO" if args.aplicar else "SIMULAÇÃO (nada é gravado)"
    print(f"== {args.comando}: {modo} ==")
    if args.comando == "segmento":
        conta = cmd_segmento(sb, args.aplicar)
    elif args.comando == "cards":
        conta = cmd_cards(sb, args.aplicar, args.dias)
    else:
        conta = cmd_presos(sb, args.aplicar, args.com_contato_automatico)
    for chave, n in sorted(conta.items(), key=lambda kv: -kv[1]):
        print(f"{n:>5}  {chave}")
    print(f"{sum(conta.values()):>5}  total")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
